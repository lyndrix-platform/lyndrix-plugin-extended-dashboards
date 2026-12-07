// Everything a tap can trigger: `call()` and its rules.
//
//   - the request is always sent, whether or not the live stream is open (the
//     host connects an account by itself for a single call). `503
//     not_connected` and a network failure mean "not reachable right now": one
//     toast, the busy marker ends, nothing is retried;
//   - a card that is read-only never sends;
//   - confirmation: a card whose effective config says `confirm: true` asks
//     first and sends `confirmed: true` at once; otherwise a 409
//     `confirmation_required` asks and repeats with `confirmed: true`;
//   - the entity is busy until its next state arrives or 4 s pass (without an
//     open stream no state arrives: the 4 s end it, and the card shows the last
//     state it knows, not a guess);
//   - every error code becomes a translated toast (errors.ts), the server's
//     message at most as a quiet second line.
import { DashApiError, dashApi } from './api'
import { errorTextKey } from './errors'
import { getSession } from './session'
import { clearBusy, entityStore, markBusy } from './store'
import { askConfirm, showToast } from './uiState'

/** Toast for an error. Unknown codes get the generic text plus the server's message as detail. */
export function toastError(err: unknown): void {
  if (err instanceof DashApiError) {
    const key = errorTextKey(err.code, err.status)
    showToast({ tone: 'error', key, detail: key === 'dash.errors.generic' ? err.message : undefined })
  } else {
    showToast({ tone: 'error', key: 'dash.errors.generic' })
  }
}

export const toastKey = (key: string, tone: 'info' | 'ok' | 'error' = 'info', params?: Record<string, string | number>): void =>
  showToast({ tone, key, params })

function nameOf(entityId: string): string {
  const friendly = entityStore.get(entityId)?.a.friendly_name
  return typeof friendly === 'string' && friendly ? friendly : entityId.split('/').pop() ?? entityId
}

async function send(dashboardId: string, entity: string, action: string, data: Record<string, unknown>, confirmed: boolean): Promise<boolean> {
  markBusy(entity)
  try {
    await dashApi.action(dashboardId, entity, action, data, confirmed)
    // busy clears when the entity's next state arrives (or after 4 s)
    return true
  } catch (err) {
    clearBusy(entity)
    if (err instanceof DashApiError && err.code === 'confirmation_required' && !confirmed) {
      if (!(await askConfirm(nameOf(entity)))) return false
      return send(dashboardId, entity, action, data, true)
    }
    toastError(err)
    return false
  }
}

/**
 * Run an action on an entity of the open dashboard. Resolves true when the
 * host accepted it (the new state follows on the stream, if one is open), false
 * when it was refused locally or by the host or could not be sent (a toast says why).
 */
export async function call(entity: string, action: string, data: Record<string, unknown> = {}): Promise<boolean> {
  const session = getSession()
  if (!session) return false
  const rule = session.rules.get(entity)
  if (rule?.readonly) {
    toastKey('dash.errors.readonly', 'error')
    return false
  }
  if (rule?.confirm) {
    if (!(await askConfirm(nameOf(entity)))) return false
    return send(session.dashboardId, entity, action, data, true)
  }
  return send(session.dashboardId, entity, action, data, false)
}
