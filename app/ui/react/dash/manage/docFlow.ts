// The save and conflict logic of the document editor, without React: one small
// state machine that owns the text, the base the text is compared with, the
// save in flight and the conflict. The API is injected so it can be tested.
//
// The rule it keeps: `base.revision` and `base.hash` always describe the text
// `base.text` holds. A save takes them from the PUT answer (never from a later
// read, which may already show somebody else's revision); that read only adds
// metadata, and when it shows a different document the editor enters the
// conflict state instead of calling its own text "clean at their revision".
import type { DocBody, SaveBody } from '../types'
import { conflictCurrent } from './docState'
import type { ConflictCurrent } from './docState'
import { toApiError } from './hooks'
import { readIssues } from './issues'
import type { DocIssue } from '../types'

export interface Base {
  text: string
  revision: number
  hash: string | null
  updatedAt: number | null
  updatedBy: string
}

export type SaveFailure =
  | { kind: 'invalid' }
  | { kind: 'readonly' }
  | { kind: 'forbidden' }
  | { kind: 'unauthorized' }
  | { kind: 'network' }
  | { kind: 'starting' }
  | { kind: 'busy' }
  | { kind: 'gone' }
  | { kind: 'write'; message: string; detail?: string }
  | { kind: 'other'; message: string; code: string }

export interface Conflict {
  /** the server's revision as the 409 named it, before the document was read again */
  current: ConflictCurrent | null
  loading: boolean
  /** the server's current document; null when it could not be read or is gone */
  server: DocBody | null
  gone: boolean
  /** the user chose to keep their text and look at the server's */
  compare: boolean
}

export interface FlowState {
  text: string
  base: Base
  saving: boolean
  failure: SaveFailure | null
  /** the issues of the last refusal and the text they belong to */
  refused: { forText: string; issues: DocIssue[] } | null
  conflict: Conflict | null
}

export interface FlowDeps {
  save: (text: string, expectedRevision: number) => Promise<SaveBody>
  /** reads the stored document; absent for a draft */
  load?: () => Promise<DocBody>
}

export type SaveOutcome =
  | { kind: 'ignored'; why: 'in_flight' | 'conflict_choice' }
  /** `followUp` settles once the read after the outcome is in; it yields that read when it is the document we wrote. */
  | { kind: 'saved'; res: SaveBody; followUp: Promise<DocBody | null> }
  | { kind: 'conflict'; followUp: Promise<DocBody | null> }
  | { kind: 'failed'; failure: SaveFailure; error: unknown; followUp: Promise<DocBody | null> }

export const baseOf = (doc: DocBody): Base => ({
  text: doc.content, revision: doc.revision, hash: doc.content_hash, updatedAt: doc.updated_at, updatedBy: doc.updated_by,
})

/** Does this read show the document we just wrote? */
const showsSaved = (fresh: DocBody, base: Base): boolean =>
  fresh.content_hash !== null && base.hash !== null ? fresh.content_hash === base.hash : fresh.content === base.text

export class DocFlow {
  private state: FlowState
  private listeners = new Set<() => void>()
  /** counts server reads for a conflict: only the latest may land */
  private readSeq = 0
  /** latest follow-up of a save, so an older one cannot overwrite newer state */
  private saveSeq = 0
  private inFlight = false

  constructor(private deps: FlowDeps, text: string, base: Base) {
    this.state = { text, base, saving: false, failure: null, refused: null, conflict: null }
  }

  getState = (): FlowState => this.state
  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn)
    return () => this.listeners.delete(fn)
  }
  private set(patch: Partial<FlowState>): void {
    this.state = { ...this.state, ...patch }
    this.listeners.forEach((fn) => fn())
  }

  setText(text: string): void {
    this.set({ text, failure: this.state.failure?.kind === 'invalid' ? null : this.state.failure })
  }
  setFailure(failure: SaveFailure | null): void {
    this.set({ failure })
  }
  clearRefused(): void {
    this.set({ refused: null })
  }

  /** The conflict choices are open: saving must wait for one of them. */
  needsChoice(): boolean {
    const c = this.state.conflict
    return c !== null && !c.compare && !c.gone
  }

  async save(): Promise<SaveOutcome> {
    if (this.inFlight) return { kind: 'ignored', why: 'in_flight' }
    if (this.needsChoice()) return { kind: 'ignored', why: 'conflict_choice' }
    this.inFlight = true
    const { text, conflict, base } = this.state
    const expected = conflict?.gone ? 0 : base.revision
    this.set({ saving: true, failure: null })
    try {
      const res = await this.deps.save(text, expected)
      const mine: Base = { text, revision: res.revision ?? -1, hash: res.content_hash ?? null, updatedAt: base.updatedAt, updatedBy: base.updatedBy }
      const seq = ++this.saveSeq
      // The answer names the revision our text became; without it the base is unknown until a read proves it.
      const known = res.revision !== undefined && res.content_hash !== undefined
      this.set({ saving: false, refused: null, conflict: null, failure: null, base: known ? mine : { ...base, text, revision: base.revision, hash: null } })
      this.inFlight = false
      return { kind: 'saved', res, followUp: this.settleAfterSave(seq, mine, known) }
    } catch (err) {
      this.inFlight = false
      this.set({ saving: false })
      return this.fail(err, text)
    }
  }

  /** The read after a save: metadata when it is our document, the conflict when it is not. */
  private async settleAfterSave(seq: number, mine: Base, known: boolean): Promise<DocBody | null> {
    if (!this.deps.load) return null
    let fresh: DocBody
    try {
      fresh = await this.deps.load()
    } catch {
      return null // the save went through; the metadata catches up with the next load
    }
    if (seq !== this.saveSeq) return null // another save has superseded this one
    if (showsSaved(fresh, known ? mine : { ...mine, hash: null })) {
      const b = this.state.base
      this.set({ base: { text: b.text, revision: fresh.revision, hash: fresh.content_hash, updatedAt: fresh.updated_at, updatedBy: fresh.updated_by } })
      return fresh
    }
    // Somebody else's revision exists now (or the read does not show what we wrote).
    this.readSeq++
    this.set({ conflict: { current: { revision: fresh.revision, contentHash: fresh.content_hash }, loading: false, server: fresh, gone: false, compare: false } })
    return null
  }

  private fail(err: unknown, savedText: string): SaveOutcome {
    const e = toApiError(err)
    if (e.code === 'conflict' || e.status === 409) {
      return { kind: 'conflict', followUp: this.enterConflict(conflictCurrent(e)).then(() => null) }
    }
    let failure: SaveFailure
    if (e.code === 'invalid_document') {
      this.set({ refused: { forText: savedText, issues: readIssues(e.issues) } })
      failure = { kind: 'invalid' }
    } else if (e.code === 'read_only') failure = { kind: 'readonly' }
    else if (e.status === 401) failure = { kind: 'unauthorized' }
    else if (e.status === 403) failure = { kind: 'forbidden' }
    else if (e.status === 0) failure = { kind: 'network' }
    else if (e.code === 'not_ready') failure = { kind: 'starting' }
    else if (e.code === 'source_busy') failure = { kind: 'busy' }
    else if (e.status === 404) failure = { kind: 'gone' }
    else if (e.code === 'write_failed') failure = { kind: 'write', message: e.message, detail: typeof e.detail === 'string' ? e.detail : undefined }
    else failure = { kind: 'other', message: e.message, code: e.code }
    this.set({ failure })
    return { kind: 'failed', failure, error: e, followUp: Promise.resolve(null) }
  }

  /** Failures of other calls the editor makes (delete, restore) go through the same mapping. */
  failWith(err: unknown): SaveOutcome {
    return this.fail(err, this.state.text)
  }

  private async enterConflict(current: ConflictCurrent | null): Promise<void> {
    this.set({ conflict: { current, loading: true, server: null, gone: false, compare: false } })
    await this.readServer(current)
  }

  private async readServer(current: ConflictCurrent | null): Promise<void> {
    const seq = ++this.readSeq
    try {
      if (!this.deps.load) throw new Error('no loader')
      const server = await this.deps.load()
      if (seq !== this.readSeq) return
      this.set({ conflict: { current: { revision: server.revision, contentHash: server.content_hash }, loading: false, server, gone: false, compare: false } })
    } catch (err) {
      if (seq !== this.readSeq) return
      this.set({ conflict: { current, loading: false, server: null, gone: toApiError(err).status === 404, compare: false } })
    }
  }

  /** The server's document could not be read after a conflict: ask again. The user's text is untouched. */
  async reloadServer(): Promise<void> {
    const c = this.state.conflict
    if (!c || c.loading || c.server || c.gone) return
    this.set({ conflict: { ...c, loading: true } })
    await this.readServer(c.current)
  }

  /** Keep my text; the base becomes the server's document, so the next save names the revision the user looked at. */
  keepMine(): void {
    const c = this.state.conflict
    if (!c?.server) return
    this.set({ base: baseOf(c.server), conflict: { ...c, compare: true }, failure: null })
  }

  /** Take the server's version: text and base are both the server's document. */
  takeTheirs(): DocBody | null {
    const server = this.state.conflict?.server ?? null
    if (!server) return null
    this.set({ text: server.content, base: baseOf(server), conflict: null, failure: null, refused: null })
    return server
  }

  /**
   * Put back a text kept from an expired session. It was written on top of `stored`;
   * when the document has moved since, the conflict choices open instead of letting
   * the next save overwrite the newer revision.
   */
  restoreText(text: string, stored: { revision: number; hash: string | null }, server: DocBody): void {
    const same = stored.hash !== null && server.content_hash !== null ? stored.hash === server.content_hash : stored.revision === server.revision
    this.set({
      text,
      failure: null,
      conflict: same ? null : { current: { revision: server.revision, contentHash: server.content_hash }, loading: false, server, gone: false, compare: false },
    })
  }
}
