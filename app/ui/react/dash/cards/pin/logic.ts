// What the `pin` card shows, and what an answer of the approval routes means. Pure.
import { DashApiError } from '../../api'
import type { ElevationView } from '../../../lib/elevation'
import type { JarvisView } from '../../../lib/jarvis'
import type { PinStatus } from '../../types'

export type Failure =
  | 'wrong_pin' | 'client_not_allowed' | 'locked' | 'not_configured' | 'disabled'
  | 'forbidden' | 'not_installed' | 'unavailable' | 'rate_limited' | 'network' | 'unauthorized' | 'failed'

/** Without a `retry_after` a lockout is looked up again after this. */
const DEFAULT_RETRY_S = 60

export interface Problem {
  kind: Failure
  retryAfter: number | null
  /** Everything is locked until an admin unlocks it; `retry_after` is only a placeholder then. */
  global?: boolean
}

export function problemOf(err: unknown): Problem {
  const plain = (kind: Failure): Problem => ({ kind, retryAfter: null })
  if (!(err instanceof DashApiError)) return plain('failed')
  if (err.code === 'locked' || err.status === 423) {
    const body = Number(err.body?.retry_after)
    const header = err.retryAfterMs != null ? err.retryAfterMs / 1000 : NaN
    const seconds = body > 0 ? body : header > 0 ? header : DEFAULT_RETRY_S
    return err.body?.scope === 'global' ? { kind: 'locked', retryAfter: null, global: true } : { kind: 'locked', retryAfter: seconds }
  }
  if (err.code === 'wrong_pin') return plain('wrong_pin')
  if (err.code === 'client_not_allowed') return plain('client_not_allowed')
  if (err.code === 'not_configured') return plain('not_configured')
  if (err.code === 'disabled') return plain('disabled')
  if (err.status === 0) return plain('network')
  if (err.status === 401) return plain('unauthorized')
  if (err.status === 403) return plain('forbidden')
  if (err.status === 404) return plain('not_installed')
  if (err.status === 429) return plain('rate_limited')
  if (err.status === 502 || err.status === 503 || err.status === 504) return plain('unavailable')
  return plain('failed')
}

export type StatusState =
  | { phase: 'loading' }
  | { phase: 'ready'; data: PinStatus }
  | { phase: 'error'; kind: Failure }

export type VoiceBlock = 'off' | 'error' | 'muted' | 'connecting' | 'unsupported' | 'waiting'

export type CardView =
  | { kind: 'old_shell' }
  | { kind: 'no_client' }
  | { kind: 'elevated'; until: number }
  | { kind: 'activating' }
  | { kind: 'readonly' }
  | { kind: 'loading' }
  | { kind: 'error'; failure: Failure }
  | { kind: 'not_configured' }
  | { kind: 'disabled' }
  | { kind: 'lockout' }
  | { kind: 'lockout_all' }
  | { kind: 'voice'; why: VoiceBlock }
  | { kind: 'ready' }

export interface CardInput {
  hasDialog: boolean
  client: string | null
  readonly: boolean
  status: StatusState
  /** local epoch ms */
  lockedUntil: number | null
  /** Locked for every tablet, with no end of its own. */
  lockedAll: boolean
  now: number
  voice: Pick<JarvisView, 'phase' | 'muted'>
  link: Pick<ElevationView, 'connected' | 'unsupported' | 'nonce' | 'pending' | 'until'>
}

function voiceBlock({ voice, link }: CardInput): VoiceBlock | null {
  if (voice.phase === 'off') return 'off'
  if (voice.phase === 'error') return 'error'
  if (voice.muted) return 'muted'
  if (!link.connected) return 'connecting'
  if (link.nonce === null) return link.unsupported ? 'unsupported' : 'waiting'
  return null
}

export function cardView(input: CardInput): CardView {
  const { status, link } = input
  if (!input.hasDialog) return { kind: 'old_shell' }
  if (!input.client) return { kind: 'no_client' }
  // What the connection says comes first: an unlocked tablet must always show its lock button.
  if (link.until !== null) return { kind: 'elevated', until: link.until }
  if (link.pending) return { kind: 'activating' }
  if (input.readonly) return { kind: 'readonly' }
  if (status.phase === 'loading') return { kind: 'loading' }
  if (status.phase === 'error') {
    return status.kind === 'not_configured' || status.kind === 'disabled' ? { kind: status.kind } : { kind: 'error', failure: status.kind }
  }
  if (!status.data.configured) return { kind: 'not_configured' }
  if (!status.data.enabled) return { kind: 'disabled' }
  if (input.lockedAll) return { kind: 'lockout_all' }
  if (input.lockedUntil !== null && input.lockedUntil > input.now) return { kind: 'lockout' }
  const why = voiceBlock(input)
  return why ? { kind: 'voice', why } : { kind: 'ready' }
}
