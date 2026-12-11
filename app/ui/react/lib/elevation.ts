// The PIN approval on the Jarvis socket (the `pin` card).
//
//   server → tablet  {"type":"session","nonce":…}                      after hello; a server without it cannot unlock
//                    {"type":"elevated","until":<unix seconds>}
//                    {"type":"elevation_ended","reason":"expired|locked|reconnect|muted|rejected"}
//                    {"type":"elevated_transcript","id":…,"text":…}    heard sentence, waits for a tap
//                    {"type":"elevated_approval","task_id":…,"qid":…,"text":…}   a run asks back, waits for a tap
//   tablet → server  {"type":"elevate","grant":…}   {"type":"lock"}   {"type":"talk"}
//                    {"type":"send","id":…}   {"type":"cancel","id":…}
//                    {"type":"decide","task_id":…,"qid":…,"decision":"approve|deny"}
//
// `qid` is the voice server's SHA-256 of the question text it passed on. The answer carries the `qid` of
// exactly the question that was on screen; one that is not shown as it was sent can only be denied.
//
// This module holds what the connection says and sends what a tap asks for. It
// never sends `send` or `decide` on its own. The grant passes through
// `elevate()` to the socket and is kept nowhere; nothing here is logged or stored.
// lib/jarvis.ts feeds it; no React, no audio.
import { ValueStore } from '../dash/kv'
import { serverNow } from '../dash/store'

export type EndReason = 'expired' | 'locked' | 'reconnect' | 'muted' | 'rejected' | 'no_answer'
export type Decision = 'approve' | 'deny'
type Id = string | number

export interface Transcript {
  id: Id
  text: string
  /** The sentence is longer than can be shown: it may only be discarded. */
  truncated: boolean
}
/** Why a question can only be denied: the text is cut, carries hidden characters, or came without a `qid`. */
export type Unapprovable = 'truncated' | 'altered' | 'unbound'
export interface Approval {
  taskId: Id
  /** Binds the answer to this text. */
  qid: string | null
  text: string
  denyOnly: Unapprovable | null
  /** It took the place of an earlier question of the same task. */
  replaced: boolean
  /** Changes with every new question, so the buttons start over. */
  seq: number
}

export interface ElevationView {
  /** The socket is open and `hello` is sent. */
  connected: boolean
  /** No `session` arrived on this connection in time. */
  unsupported: boolean
  nonce: Id | null
  /** `elevate` is sent, `elevated` not yet received. */
  pending: boolean
  /** Unix seconds; set while the connection is elevated. */
  until: number | null
  /** Why the last approval ended. */
  ended: EndReason | null
  /** Between a tap on "talk" and the transcript. */
  talking: boolean
  transcript: Transcript | null
  approvals: Approval[]
}

const IDLE = { pending: false, until: null, talking: false, transcript: null, approvals: [] as Approval[] }
const START: ElevationView = { connected: false, unsupported: false, nonce: null, ended: null, ...IDLE }

export const SESSION_GRACE_MS = 5000
export const ELEVATE_TIMEOUT_MS = 10_000
export const TALK_TIMEOUT_MS = 30_000
/** No `recording` within this after a tap: the server dropped the `talk`. */
export const TALK_START_MS = 4000
export const MAX_TRANSCRIPT = 2000
export const MAX_APPROVAL_TEXT = 8000
const MAX_APPROVALS = 10
const REASONS = new Set<string>(['expired', 'locked', 'reconnect', 'muted', 'rejected'])

const isId = (value: unknown): value is Id =>
  (typeof value === 'string' && value.length > 0 && value.length <= 256) || (typeof value === 'number' && Number.isFinite(value))

// Control, format (direction overrides, zero width) and line separator characters could make a text read other
// than it is. Line breaks and tabs stay.
const HIDDEN = /(?![\n\t])[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/gu
const visible = (value: unknown): string => (typeof value === 'string' ? value.replace(HIDDEN, '') : '')
const QID = /^[0-9a-f]{64}$/i

export class Elevation {
  readonly view = new ValueStore<ElevationView>(START)
  private send: ((message: Record<string, unknown>) => void) | null = null
  private endListeners = new Set<(reason: EndReason) => void>()
  private graceTimer: ReturnType<typeof setTimeout> | undefined
  private elevateTimer: ReturnType<typeof setTimeout> | undefined
  private expiryTimer: ReturnType<typeof setTimeout> | undefined
  private talkTimer: ReturnType<typeof setTimeout> | undefined
  private startTimer: ReturnType<typeof setTimeout> | undefined
  private heard = false
  private seq = 0

  /** Runs once for every approval that stops, whatever the reason; returns the remover. */
  onEnd(listener: (reason: EndReason) => void): () => void {
    this.endListeners.add(listener)
    return () => {
      this.endListeners.delete(listener)
    }
  }

  // ── From the socket ───────────────────────────────────────────────────────

  open(send: (message: Record<string, unknown>) => void): void {
    this.close()
    this.send = send
    this.patch({ connected: true })
    this.graceTimer = setTimeout(() => this.patch({ unsupported: true }), SESSION_GRACE_MS)
  }

  /** The connection is gone, and with it the approval (the server holds it per connection). */
  close(): void {
    this.send = null
    clearTimeout(this.graceTimer)
    this.end('reconnect')
    this.patch({ connected: false, unsupported: false, nonce: null })
  }

  /** The assistant's state, to notice a "talk" that heard nothing. */
  state(state: string): void {
    if (!this.view.get().talking) return
    if (state === 'recording') {
      this.heard = true
      clearTimeout(this.startTimer)
    } else if (this.heard && (state === 'idle' || state === 'listening' || state === 'error')) this.stopTalking()
  }

  message(message: Record<string, unknown>): void {
    const view = this.view.get()
    if (!view.connected) return
    switch (message.type) {
      case 'session':
        if (!isId(message.nonce)) break
        clearTimeout(this.graceTimer)
        this.patch({ nonce: message.nonce, unsupported: false })
        break
      case 'elevated': {
        const until = Number(message.until)
        // Nothing was asked for from here: take it back instead of showing it.
        if (!view.pending && view.until === null) {
          this.send?.({ type: 'lock' })
          break
        }
        if (!Number.isFinite(until)) break
        clearTimeout(this.elevateTimer)
        clearTimeout(this.expiryTimer)
        this.patch({ pending: false, until, ended: null })
        const left = until * 1000 - serverNow()
        if (left <= 0) this.expire()
        else this.expiryTimer = setTimeout(() => this.expire(), left)
        break
      }
      case 'elevation_ended':
        this.end(REASONS.has(String(message.reason)) ? (message.reason as EndReason) : 'locked')
        break
      case 'elevated_transcript': {
        const text = visible(message.text)
        if (view.until === null || !isId(message.id) || !text) break
        this.stopTalking()
        this.patch({ transcript: { id: message.id, text: text.slice(0, MAX_TRANSCRIPT), truncated: text.length > MAX_TRANSCRIPT } })
        break
      }
      case 'elevated_approval':
        this.ask(message)
        break
    }
  }

  // ── Taps ──────────────────────────────────────────────────────────────────

  /** Hand the grant to the voice server; false when it was not made for this connection. */
  elevate(grant: string, nonce: Id): boolean {
    const view = this.view.get()
    if (!this.send || view.nonce !== nonce) return false
    this.send({ type: 'elevate', grant })
    this.patch({ pending: true, ended: null })
    clearTimeout(this.elevateTimer)
    this.elevateTimer = setTimeout(() => this.end('no_answer', true), ELEVATE_TIMEOUT_MS)
    return true
  }

  lock(): void {
    this.end('locked', true)
  }

  /** The microphone was muted: that ends an approval. */
  muted(): void {
    this.end('muted', true)
  }

  talk(): void {
    const view = this.view.get()
    if (!this.send || view.until === null || view.talking || view.transcript) return
    this.send({ type: 'talk' })
    this.heard = false
    this.patch({ talking: true })
    this.talkTimer = setTimeout(() => this.stopTalking(), TALK_TIMEOUT_MS)
    // The server ignores `talk` while it speaks or thinks, and says nothing about it.
    this.startTimer = setTimeout(() => {
      if (!this.heard) this.stopTalking()
    }, TALK_START_MS)
  }

  sendTranscript(id: Id): void {
    this.answerTranscript('send', id)
  }

  cancelTranscript(id: Id): void {
    this.answerTranscript('cancel', id)
  }

  /** `shown` is the question on screen; a tap on one that was replaced meanwhile answers nothing. */
  decide(shown: Pick<Approval, 'taskId' | 'seq'>, decision: Decision): void {
    const view = this.view.get()
    const entry = view.approvals.find((a) => a.taskId === shown.taskId)
    if (!this.send || view.until === null || !entry || entry.seq !== shown.seq || (entry.denyOnly && decision === 'approve')) return
    this.send({ type: 'decide', task_id: entry.taskId, ...(entry.qid ? { qid: entry.qid } : {}), decision })
    this.patch({ approvals: view.approvals.filter((a) => a !== entry) })
  }

  // ── Internal ──────────────────────────────────────────────────────────────

  private ask(message: Record<string, unknown>) {
    const view = this.view.get()
    const taskId = message.task_id
    if (view.until === null || !isId(taskId)) return
    const known = view.approvals.find((a) => a.taskId === taskId)
    const text = visible(message.text)
    if (!text) {
      // Nothing to show: the earlier question of this task is not the open one any more either.
      if (known) this.patch({ approvals: view.approvals.filter((a) => a !== known) })
      return
    }
    const qid = typeof message.qid === 'string' && QID.test(message.qid) ? message.qid : null
    const altered = text !== String(message.text).replace(/\r\n/g, '\n')
    const shown = text.slice(0, MAX_APPROVAL_TEXT)
    const denyOnly: Unapprovable | null =
      text.length > MAX_APPROVAL_TEXT ? 'truncated' : altered ? 'altered' : qid === null ? 'unbound' : null
    // The same question again changes nothing; the buttons stay as they are.
    if (known && known.qid === qid && known.text === shown && known.denyOnly === denyOnly) return
    // Beyond the limit a question stays unanswered, which the server counts as "deny".
    if (!known && view.approvals.length >= MAX_APPROVALS) return
    const entry: Approval = { taskId, qid, text: shown, denyOnly, replaced: !!known, seq: ++this.seq }
    this.patch({ approvals: known ? view.approvals.map((a) => (a === known ? entry : a)) : [...view.approvals, entry] })
  }

  private answerTranscript(type: 'send' | 'cancel', id: Id) {
    const view = this.view.get()
    if (!this.send || view.until === null || view.transcript?.id !== id) return
    if (type === 'send' && view.transcript.truncated) return
    this.send({ type, id })
    this.patch({ transcript: null })
  }

  private stopTalking() {
    clearTimeout(this.talkTimer)
    clearTimeout(this.startTimer)
    this.patch({ talking: false })
  }

  private expire() {
    // The server ends it on its own; the lock covers a clock that runs ahead.
    this.end('expired', true)
  }

  private end(reason: EndReason, lock = false) {
    const view = this.view.get()
    if (!view.pending && view.until === null) return
    clearTimeout(this.elevateTimer)
    clearTimeout(this.expiryTimer)
    clearTimeout(this.talkTimer)
    clearTimeout(this.startTimer)
    if (lock) this.send?.({ type: 'lock' })
    this.patch({ ...IDLE, approvals: [], ended: reason })
    this.endListeners.forEach((listener) => listener(reason))
  }

  private patch(change: Partial<ElevationView>) {
    const current = this.view.get()
    const keys = Object.keys(change) as (keyof ElevationView)[]
    if (keys.every((key) => Object.is(current[key], change[key]))) return
    this.view.set({ ...current, ...change })
  }
}

/** One per page, like the Jarvis client. */
export const elevation = new Elevation()
