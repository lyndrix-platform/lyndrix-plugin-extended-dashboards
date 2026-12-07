// Pure rules about what the document API says, kept out of the components so
// they can be tested: the three states of `writable`, the server's revision
// carried by a 409, and what a document holds of a refused text.
import type { DocBody } from '../types'

export type WriteState = 'yes' | 'no' | 'unknown'

/** `null` (and a missing value) is "never checked": the editor lets the user edit and the save attempt decides. */
export const writeState = (writable: boolean | null | undefined): WriteState => (writable === true ? 'yes' : writable === false ? 'no' : 'unknown')

/** Only a clear `false` is read-only. */
export const isReadOnly = (writable: boolean | null | undefined): boolean => writable === false

export interface ConflictCurrent {
  revision: number
  contentHash: string | null
}

/**
 * The server's current revision out of the body of a `409 conflict`
 * (`error.current = {revision, content_hash}`); null when the body has none.
 */
export function conflictCurrent(err: { body?: Record<string, unknown> } | null | undefined): ConflictCurrent | null {
  const current = err?.body?.current
  if (typeof current !== 'object' || current === null || Array.isArray(current)) return null
  const { revision, content_hash: hash } = current as Record<string, unknown>
  if (typeof revision !== 'number' || !Number.isInteger(revision) || revision < 0) return null
  return { revision, contentHash: typeof hash === 'string' && hash ? hash : null }
}

/**
 * `text`: the refused text is there (show it). `unavailable`: stored issues
 * exist but no text (older server, or the text is gone). `none`: nothing was refused.
 */
export type RejectedState = 'text' | 'unavailable' | 'none'

export function rejectedState(doc: Pick<DocBody, 'error' | 'rejected_content'>): RejectedState {
  if (typeof doc.rejected_content === 'string') return 'text'
  return doc.error && doc.error.length > 0 ? 'unavailable' : 'none'
}
