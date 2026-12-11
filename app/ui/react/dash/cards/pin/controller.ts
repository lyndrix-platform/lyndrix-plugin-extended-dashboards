// The flows of the `pin` card: read the status, trade a PIN for a grant, hand
// the grant to the voice socket, revoke. One state per page; the PIN and the
// grant live only in the arguments and locals below.
import { dashApi } from '../../api'
import { ValueStore } from '../../kv'
import { serverNow } from '../../store'
import { elevation } from '../../../lib/elevation'
import { problemOf } from './logic'
import type { Failure, StatusState } from './logic'

export type DialogError = Failure | 'voice_lost'

export interface PinState {
  status: StatusState
  submitting: boolean
  dialogError: DialogError | null
  /** local epoch ms */
  lockedUntil: number | null
  /** Locked until an admin unlocks it: no countdown. */
  lockedAll: boolean
  /** The server did not confirm a revocation: the approval may run until then (Unix seconds). */
  unrevoked: number | null
}

const START: PinState = { status: { phase: 'loading' }, submitting: false, dialogError: null, lockedUntil: null, lockedAll: false, unrevoked: null }
export const pinStore = new ValueStore<PinState>(START)
const patch = (change: Partial<PinState>) => pinStore.set({ ...pinStore.get(), ...change })

/** The approval this page asked for and has not seen end. */
let current: { id: string | number; expiresAt: number } | null = null
let tablet: string | null = null
let statusRound = 0

export async function refreshStatus(client: string): Promise<void> {
  tablet = client
  const round = ++statusRound
  try {
    const data = await dashApi.pinStatus(client)
    if (round !== statusRound) return
    const until = Number(data.locked_until)
    // The server's time, turned into this tablet's clock.
    // Locked for all tablets: the time the server names is no promise and is not counted down.
    const lockedAll = data.scope === 'global'
    const lockedUntil = !lockedAll && data.locked_until && Number.isFinite(until) ? Date.now() + (until * 1000 - serverNow()) : null
    patch({
      status: { phase: 'ready', data },
      lockedUntil,
      lockedAll,
      unrevoked: data.active ? pinStore.get().unrevoked : null,
    })
    // The emergency switch, or the configuration gone: this tablet locks itself.
    if (!data.enabled || !data.configured) elevation.lock()
  } catch (err) {
    if (round !== statusRound) return
    const { kind } = problemOf(err)
    // A hiccup keeps what was known.
    if ((kind === 'network' || kind === 'unavailable') && pinStore.get().status.phase === 'ready') return
    patch({ status: { phase: 'error', kind } })
  }
}

/** Take an approval back; a 404 means the server no longer knows it. */
export async function revoke(id: string | number, expiresAt: number): Promise<void> {
  try {
    await dashApi.pinRevoke(id)
    patch({ unrevoked: null })
  } catch (err) {
    if (problemOf(err).kind !== 'not_installed') patch({ unrevoked: expiresAt })
  }
  if (tablet) await refreshStatus(tablet)
}

// However an approval ends, the server record goes with it.
elevation.onEnd((reason) => {
  const ended = current
  current = null
  // Not a leftover while the revocation is under way; the next status says whether it is gone.
  const { status } = pinStore.get()
  if (ended && status.phase === 'ready' && status.data.active?.approval_id === ended.id) {
    patch({ status: { phase: 'ready', data: { ...status.data, active: null } } })
  }
  if (ended && reason !== 'expired') void revoke(ended.id, ended.expiresAt)
  else if (tablet) void refreshStatus(tablet)
})

export const clearDialogError = (): void => patch({ dialogError: null })

/** True when the grant is on its way to the voice server and the dialog can close. */
export async function submitPin(client: string, pin: string): Promise<boolean> {
  if (pinStore.get().submitting) return false
  tablet = client
  const { nonce, connected } = elevation.view.get()
  if (!connected || nonce === null) {
    patch({ dialogError: 'voice_lost' })
    return false
  }
  patch({ submitting: true, dialogError: null, unrevoked: null })
  try {
    const answer = await dashApi.pinApprove(client, nonce, pin)
    if (typeof answer?.grant !== 'string' || !answer.grant || answer.approval_id === undefined) {
      patch({ dialogError: 'failed' })
      return false
    }
    current = { id: answer.approval_id, expiresAt: answer.expires_at }
    if (elevation.elevate(answer.grant, nonce)) return true
    // The connection changed while the PIN was checked: the grant is for the old one.
    current = null
    patch({ dialogError: 'voice_lost' })
    void revoke(answer.approval_id, answer.expires_at)
    return false
  } catch (err) {
    const { kind, retryAfter, global } = problemOf(err)
    patch({
      dialogError: kind,
      ...(retryAfter ? { lockedUntil: Date.now() + retryAfter * 1000 } : {}),
      ...(global ? { lockedAll: true, lockedUntil: null } : {}),
    })
    // A wrong PIN may have been the one that locks.
    if (kind !== 'locked') await refreshStatus(client)
    return false
  } finally {
    patch({ submitting: false })
  }
}

/** For tests. */
export function resetPin(): void {
  current = null
  tablet = null
  statusRound += 1
  pinStore.set(START)
}
