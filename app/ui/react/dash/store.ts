// Entity store, busy flags, connector access, link state and the server clock.
//
// The point (as in lib/store.ts): a light changing re-renders the cards that
// read that light, not the page. Every hook subscribes to exactly the ids it
// draws; the store hands out a new object only for an entity that changed.
import * as React from 'react'
import type { ConnectorAccess, EntityState, LinkState, StateEvent } from './types'
import { KeyedStore, ValueStore } from './kv'
import type { Listener } from './kv'

/** Entities by qualified id (`connector/domain.object_id`). */
export const entityStore = new KeyedStore<EntityState>()
/** Entities waiting for the next state after a switch. */
export const busyStore = new KeyedStore<true>()
export const connectorsStore = new ValueStore<ConnectorAccess[]>([])
export const linkStore = new ValueStore<LinkState>({ phase: 'connecting' })

// ─── Server clock ─────────────────────────────────────────────────────────────

/** serverNow − Date.now(), so countdowns survive a wrong tablet clock. */
let skewMs = 0
export const serverNow = (): number => Date.now() + skewMs
export const clockSkew = (): number => skewMs
/** Feed with `ping.now`, `GET /timers` `now` (epoch seconds). */
export function setServerNow(epochSeconds: number): void {
  if (Number.isFinite(epochSeconds)) skewMs = epochSeconds * 1000 - Date.now()
}

// ─── Busy ─────────────────────────────────────────────────────────────────────

export const BUSY_TIMEOUT_MS = 4000
const busyTimers = new Map<string, ReturnType<typeof setTimeout>>()
// Entities with an open request: a state arriving on the stream does not end their busy marker.
const held = new Set<string>()

/** Mark an entity busy until its next state arrives, or 4 s pass. */
export function markBusy(id: string): void {
  clearTimeout(busyTimers.get(id))
  busyStore.set(id, true)
  busyTimers.set(id, setTimeout(() => clearBusy(id), BUSY_TIMEOUT_MS))
}

/** Busy while a request is open: no timeout, the caller ends it (`settleBusy` / `clearBusy`). */
export function holdBusy(id: string): void {
  clearTimeout(busyTimers.get(id))
  busyTimers.delete(id)
  held.add(id)
  busyStore.set(id, true)
}

/** The request was accepted: busy holds for the stream's confirmation, 4 s at the latest. */
export function settleBusy(id: string): void {
  held.delete(id)
  markBusy(id)
}

/** The request failed: busy ends now. */
export function releaseBusy(id: string): void {
  held.delete(id)
  clearBusy(id)
}

export function clearBusy(id: string): void {
  if (held.has(id)) return
  clearTimeout(busyTimers.get(id))
  busyTimers.delete(id)
  busyStore.set(id, undefined)
}

// ─── What one stream shows ────────────────────────────────────────────────────

const sameJson = (a: unknown, b: unknown): boolean => a === b || JSON.stringify(a) === JSON.stringify(b)

/**
 * Applies stream events to the store and remembers which entities this stream
 * put there, so a new snapshot (or stopping) removes what it no longer has.
 */
export class EntityFeed {
  private seen = new Set<string>()

  /** Replace everything this stream showed with `states`. */
  applySnapshot(states: Record<string, EntityState>): void {
    for (const id of this.seen) if (!(id in states)) this.remove(id)
    this.seen = new Set(Object.keys(states))
    for (const [id, state] of Object.entries(states)) {
      const old = entityStore.get(id)
      // A resync usually repeats what is there: keep the old object so nothing re-renders.
      entityStore.set(id, old && sameJson(old, state) ? old : state)
      clearBusy(id)
    }
  }

  /** `state` event: each entity is REPLACED as a whole (no attribute merging); `null` removes it. */
  applyState(change: StateEvent): void {
    for (const [id, state] of Object.entries(change)) {
      if (state === null) {
        this.seen.delete(id)
        this.remove(id)
      } else {
        this.seen.add(id)
        entityStore.set(id, state)
        clearBusy(id)
      }
    }
  }

  /** Remove everything this stream showed. */
  drop(): void {
    for (const id of this.seen) this.remove(id)
    this.seen.clear()
  }

  private remove(id: string): void {
    entityStore.set(id, undefined)
    clearBusy(id)
  }
}

// ─── Hooks ────────────────────────────────────────────────────────────────────

const noopSubscribe = () => () => {}
const undefinedSnapshot = () => undefined

/** One entity, or undefined when the host does not (yet) know it. Re-renders only when it changes. */
export function useEntity(id: string | null | undefined): EntityState | undefined {
  const subscribe = React.useCallback((l: Listener) => (id ? entityStore.subscribe(id, l) : noopSubscribe()), [id])
  return React.useSyncExternalStore(subscribe, id ? () => entityStore.get(id) : undefinedSnapshot)
}

export function useBusy(id: string | null | undefined): boolean {
  const subscribe = React.useCallback((l: Listener) => (id ? busyStore.subscribe(id, l) : noopSubscribe()), [id])
  return React.useSyncExternalStore(subscribe, id ? () => busyStore.get(id) === true : () => false)
}

/** Equal for rendering purposes: same primitive, same reference, or same JSON. */
export function sameValue(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) return true
  if (typeof a !== 'object' || typeof b !== 'object' || a === null || b === null) return false
  if (Array.isArray(a) !== Array.isArray(b)) return false
  const ak = Object.keys(a)
  if (ak.length === Object.keys(b).length && ak.every((k) => Object.is((a as Record<string, unknown>)[k], (b as Record<string, unknown>)[k]))) return true
  return sameJson(a, b)
}

/**
 * Several entities at once, optionally reduced to one derived value. Without
 * `compute` the result is `{id: state | undefined}`. The card re-renders only
 * when the derived value changes (compared by value), so `compute` may return
 * an object or array; keep it cheap, it runs on every store change of `ids`.
 */
export function useEntities<T = Record<string, EntityState | undefined>>(
  ids: readonly string[],
  compute?: (get: (id: string) => EntityState | undefined) => T,
): T {
  const key = ids.join('\n')
  const subscribe = React.useCallback(
    (l: Listener) => {
      const offs = key ? key.split('\n').map((id) => entityStore.subscribe(id, l)) : []
      return () => offs.forEach((off) => off())
    },
    [key],
  )
  const ref = React.useRef<{ fn: typeof compute; ids: string[]; last?: { value: T } }>({ fn: compute, ids: [...ids] })
  ref.current.fn = compute
  ref.current.ids = key ? key.split('\n') : []
  const snapshot = (): T => {
    const cur = ref.current
    const next = cur.fn
      ? cur.fn(entityStore.get)
      : (Object.fromEntries(cur.ids.map((id) => [id, entityStore.get(id)])) as unknown as T)
    if (!cur.last || !sameValue(cur.last.value, next)) cur.last = { value: next }
    return cur.last.value
  }
  return React.useSyncExternalStore(subscribe, snapshot)
}

export const useLink = (): LinkState => React.useSyncExternalStore(linkStore.subscribe, linkStore.get)
export const useConnectors = (): ConnectorAccess[] => React.useSyncExternalStore(connectorsStore.subscribe, connectorsStore.get)
/** Is the stream open, i.e. can the shown values be trusted? (Switching does not depend on it.) */
export const useLinkOpen = (): boolean => useLink().phase === 'open'
