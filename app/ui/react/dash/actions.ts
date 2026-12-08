// Everything a tap can trigger: `call()` and its rules.
//
//   - the request is always sent, whether or not the live stream is open (the
//     host connects an account by itself for a single call). `503
//     not_connected` and a network failure mean "not reachable right now": one
//     toast, the busy marker ends, nothing is retried;
//   - a card that is read-only never sends;
//   - one request per entity at a time (the host may take up to 25 s to connect and call), but a later tap is never
//     lost silently. See "Concurrency" below;
//   - confirmation: a card whose effective config says `confirm: true` asks
//     first and sends `confirmed: true` at once; otherwise a 409
//     `confirmation_required` asks and repeats with `confirmed: true`;
//   - the entity is busy while its request is open (and while an intent waits behind it), then until its next state arrives or 4 s pass (without an
//     open stream no state arrives: the 4 s end it, and the card shows the last
//     state it knows, not a guess);
//   - every error code becomes a translated toast (errors.ts), the server's
//     message at most as a quiet second line.
import { DashApiError, dashApi } from './api'
import { errorTextKey } from './errors'
import { getSession } from './session'
import { entityStore, holdBusy, releaseBusy, settleBusy } from './store'
import { askConfirm, showToast } from './uiState'

/** Toast for an error. Unknown codes get the generic text plus the server's message as detail. */
export function toastError(err: unknown): void {
  if (err instanceof DashApiError) {
    const key = errorTextKey(err.code, err.status, err.detail)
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

// Concurrency, per entity:
//   - while a request is open, the LATEST later intent is remembered and sent when the running request settles (last
//     one wins: an intermediate intent is replaced, its promise resolves false without a toast, because a newer one
//     of the same hand superseded it). Colour wheel and dimmer therefore end on the last value;
//   - STOP_LIKE actions bypass the guard and go out at once, in parallel to the running request, and discard the
//     queued intent (a stop must never wait behind a 25 s open/close or turn_on);
//   - an entity that needs confirmation (card `confirm`, or a request already waiting for its answer) is never queued
//     (a queued action must not turn up as a dialog later): the second tap says so in a toast and resolves false;
//   - if the running request fails because the host is not reachable (`not_connected`, network, timeout), the queued
//     intent is dropped (its promise resolves false) and only the running request's one toast is shown; any other
//     failure (rejected, bad parameter, ...) does not stop the queued intent from being sent;
//   - the busy marker stays on until the last request of the entity settled.

/**
 * Actions that make something stop or switch off: they bypass the one-request-per-entity guard.
 * Cover: stop_cover, stop_cover_tilt. Vacuum: stop, pause, return_to_base. Media player: media_stop, media_pause.
 * Any entity: turn_off (a turn_off must never wait behind a slow turn_on).
 */
export const STOP_LIKE: ReadonlySet<string> = new Set([
  'stop_cover', 'stop_cover_tilt', 'stop', 'pause', 'return_to_base', 'media_stop', 'media_pause', 'turn_off',
])

type Outcome = 'ok' | 'failed' | 'declined' | 'unreachable'

interface Queued { action: string; data: Record<string, unknown>; resolve: (ok: boolean) => void }
interface Slot {
  /** requests open right now (more than one only while a stop-like action runs beside another request) */
  open: number
  /** a confirmation question of this entity is on screen */
  asking: boolean
  queued?: Queued
}
const slots = new Map<string, Slot>()

const UNREACHABLE = new Set(['not_connected', 'network', 'timeout'])

async function send(slot: Slot, dashboardId: string, entity: string, action: string, data: Record<string, unknown>, confirmed: boolean): Promise<Outcome> {
  try {
    await dashApi.action(dashboardId, entity, action, data, confirmed)
    return 'ok'
  } catch (err) {
    if (err instanceof DashApiError && err.code === 'confirmation_required' && !confirmed) {
      slot.asking = true
      const yes = await askConfirm(nameOf(entity))
      slot.asking = false
      if (!yes) return 'declined'
      return send(slot, dashboardId, entity, action, data, true)
    }
    toastError(err)
    return err instanceof DashApiError && UNREACHABLE.has(err.code) ? 'unreachable' : 'failed'
  }
}

async function runOne(slot: Slot, entity: string, action: string, data: Record<string, unknown>): Promise<Outcome> {
  const session = getSession()
  if (!session) return 'declined'
  if (session.rules.get(entity)?.confirm) {
    slot.asking = true
    const yes = await askConfirm(nameOf(entity))
    slot.asking = false
    if (!yes) return 'declined'
    return send(slot, session.dashboardId, entity, action, data, true)
  }
  return send(slot, session.dashboardId, entity, action, data, false)
}

/** Runs one request and, when it was the last open one, the intent that waited behind it. */
async function execute(slot: Slot, entity: string, action: string, data: Record<string, unknown>): Promise<boolean> {
  slot.open++
  holdBusy(entity)
  let outcome: Outcome
  try {
    outcome = await runOne(slot, entity, action, data)
  } catch {
    outcome = 'failed'
  }
  slot.open--
  if (slot.open > 0) return outcome === 'ok' // a parallel request is still open; busy and the queue wait for it
  const next = slot.queued
  slot.queued = undefined
  if (next && outcome !== 'unreachable') {
    // Chained in the same tick: the busy marker never drops in between.
    void execute(slot, entity, next.action, next.data).then(next.resolve)
    return outcome === 'ok'
  }
  next?.resolve(false)
  slots.delete(entity)
  if (outcome === 'ok') settleBusy(entity)
  else releaseBusy(entity)
  return outcome === 'ok'
}

/**
 * Run an action on an entity of the open dashboard. Resolves true when the
 * host accepted it (the new state follows on the stream, if one is open), false
 * when it was refused locally or by the host, could not be sent, or was replaced by a newer intent for the same
 * entity (a toast says why, except for a replaced intent).
 */
export function call(entity: string, action: string, data: Record<string, unknown> = {}): Promise<boolean> {
  const session = getSession()
  if (!session) return Promise.resolve(false)
  const rule = session.rules.get(entity)
  if (rule?.readonly) {
    toastKey('dash.errors.readonly', 'error')
    return Promise.resolve(false)
  }
  const slot = slots.get(entity)
  if (!slot) {
    const fresh: Slot = { open: 0, asking: false }
    slots.set(entity, fresh)
    return execute(fresh, entity, action, data)
  }
  if (STOP_LIKE.has(action)) {
    if (slot.queued) {
      slot.queued.resolve(false)
      slot.queued = undefined
    }
    return execute(slot, entity, action, data)
  }
  if (rule?.confirm || slot.asking) {
    toastKey('dash.errors.busy', 'info')
    return Promise.resolve(false)
  }
  slot.queued?.resolve(false)
  return new Promise<boolean>((resolve) => {
    slot.queued = { action, data, resolve }
  })
}
