// Pure logic of the house cards: what a configuration or a state reads as.
// No React, no store: unit-tested in tests-ui/house.test.ts.
import type { CardConfig, EntityState } from '../../types'

/** An entity reference of a card list (`lights`, `covers`, `players`, …). */
export interface Ref {
  entity: string
  name?: string
  icon?: string
  mode?: string
}

/** The entries of a list field that carry an entity; anything else is skipped. */
export function refsOf(value: unknown): Ref[] {
  if (!Array.isArray(value)) return []
  const out: Ref[] = []
  for (const item of value) {
    if (typeof item !== 'object' || item === null) continue
    const raw = item as Record<string, unknown>
    if (typeof raw.entity !== 'string' || !raw.entity) continue
    out.push({
      entity: raw.entity,
      name: typeof raw.name === 'string' && raw.name ? raw.name : undefined,
      icon: typeof raw.icon === 'string' && raw.icon ? raw.icon : undefined,
      mode: typeof raw.mode === 'string' && raw.mode ? raw.mode : undefined,
    })
  }
  return out
}

export interface RoomGroup<T> {
  /** the room card's id */
  id: string
  name: string
  icon: string
  items: T[]
}

/**
 * The entries of `field` of every room card, grouped by room (in card order),
 * each entity once even when two rooms list it. Rooms without entries are left out.
 */
export function groupByRoom(rooms: readonly CardConfig[], field: 'covers' | 'scenes'): RoomGroup<Ref>[] {
  const seen = new Set<string>()
  const groups: RoomGroup<Ref>[] = []
  for (const room of rooms) {
    const items = refsOf(room[field]).filter((ref) => {
      if (seen.has(ref.entity)) return false
      seen.add(ref.entity)
      return true
    })
    if (!items.length) continue
    const name = typeof room.name === 'string' && room.name ? room.name : room.id
    groups.push({ id: room.id, name, icon: typeof room.icon === 'string' && room.icon ? room.icon : 'meeting_room', items })
  }
  return groups
}

export interface CoverStatus {
  /** translation key (root of the namespace) */
  key: string
  params?: { pct: number }
  /** how far the shutter is closed, 0 (open) to 100 (closed) */
  closed: number
}

/** "50 % zu", "fährt hoch", … for a cover state; position is the HA one (100 = open). */
export function coverStatus(state: EntityState | undefined): CoverStatus {
  if (!state || state.s === 'unavailable' || state.s === 'unknown') return { key: 'state.unavailable', closed: 0 }
  const raw = state.a.current_position
  const position = typeof raw === 'number' ? Math.min(100, Math.max(0, raw)) : state.s === 'closed' ? 0 : 100
  const closed = 100 - position
  if (state.s === 'opening') return { key: 'cover.opening', closed }
  if (state.s === 'closing') return { key: 'cover.closing', closed }
  if (closed === 0) return { key: 'cover.open', closed }
  if (closed === 100) return { key: 'cover.closed', closed }
  return { key: 'cover.closed_pct', params: { pct: closed }, closed }
}

/** The status line of the all-lights tile. */
export function allLightsStatusKey(state: EntityState | undefined): string {
  if (!state || state.s === 'unavailable' || state.s === 'unknown') return 'state.unavailable'
  return state.s === 'on' ? 'tile.some_on' : 'tile.all_dark'
}

/** "Artist · Title", else the app, else "playing" / "nothing playing" / "off". */
export function playerLine(state: EntityState | undefined): { key: string } | { text: string } {
  if (!state || state.s === 'unavailable' || state.s === 'unknown') return { key: 'state.unavailable' }
  if (state.s === 'off' || state.s === 'standby') return { key: 'media.off' }
  const text = (name: string) => (typeof state.a[name] === 'string' && state.a[name] ? (state.a[name] as string) : null)
  const track = [text('media_artist'), text('media_title')].filter(Boolean).join(' · ')
  if (track) return { text: track }
  const app = text('app_name')
  if (app) return { text: app }
  return { key: state.s === 'playing' ? 'media.playing' : 'media.idle' }
}

export const VOLUME_STEP = 0.05

/** The volume after a step, 0 to 1, two decimals. */
export function steppedVolume(volume: number, delta: number): number {
  return Math.round(Math.min(1, Math.max(0, volume + delta)) * 100) / 100
}

/** Battery suffix of a robot: a full robot in its dock needs no number. */
export function vacuumBattery(state: EntityState | undefined): number | null {
  const level = state?.a.battery_level
  if (typeof level !== 'number') return null
  return state?.s === 'docked' && level >= 100 ? null : Math.round(level)
}

export interface AwayStepResult { entity: string; action: string; name?: string; ok: boolean }

export interface AwayOutcome { ok: boolean; failed: AwayStepResult[] }

export function awayOutcome(result: { ok: boolean; steps: AwayStepResult[] }): AwayOutcome {
  const failed = result.steps.filter((step) => !step.ok)
  return { ok: result.ok && failed.length === 0, failed }
}

/** A window or door the server lists in its `409 confirmation_required` answer to "everybody leaves". */
export interface AwayOpening { entity: string; name?: string; state: 'open' | 'unknown' }

/** `error.openings` of that answer, whatever it holds; anything that is not "open" counts as unknown. */
export function awayOpeningsOf(raw: unknown): AwayOpening[] {
  if (!Array.isArray(raw)) return []
  return raw.flatMap((item): AwayOpening[] => {
    if (typeof item !== 'object' || item === null) return []
    const { entity, name, state } = item as Record<string, unknown>
    if (typeof entity !== 'string' || !entity) return []
    return [{ entity, name: typeof name === 'string' && name ? name : undefined, state: state === 'open' ? 'open' : 'unknown' }]
  })
}

export interface AwayWarnings {
  /** names of windows and doors that are open (without a live link: as last known) */
  open: string[]
  /** names whose state is not known (unavailable, unknown, not delivered) */
  unknown: string[]
  /** the live connection is not up, so the windows cannot be checked */
  unchecked: boolean
}

/**
 * What the "everybody leaves" dialog warns about. The server's list (its 409 answer) wins once there is one. Without
 * it: nothing when the check is off or nothing is configured; without an open live link the windows are "not
 * checkable" (the last known open ones are still named, unknown ones are not listed one by one).
 */
export function awayWarnings(input: {
  checking: boolean
  live: boolean
  check: { open: readonly string[]; unknown: readonly string[] }
  server: readonly AwayOpening[] | null
  nameFor: (entity: string) => string
}): AwayWarnings {
  const { checking, live, check, server, nameFor } = input
  if (server) {
    const names = (state: AwayOpening['state']) => server.filter((o) => o.state === state).map((o) => o.name ?? nameFor(o.entity))
    return { open: names('open'), unknown: names('unknown'), unchecked: false }
  }
  if (!checking) return { open: [], unknown: [], unchecked: false }
  return { open: check.open.map(nameFor), unknown: live ? check.unknown.map(nameFor) : [], unchecked: !live }
}

/** What the "away" sequence lists for one step. */
export function awayStepLabel(step: { entity: string; action: string; name?: string }): string {
  return step.name ?? `${step.entity} · ${step.action}`
}

/** The steps of `features.away`, whatever the document made of them. */
export function awayStepsOf(feature: unknown): { entity: string; action: string; name?: string }[] {
  if (typeof feature !== 'object' || feature === null) return []
  const steps = (feature as { steps?: unknown }).steps
  if (!Array.isArray(steps)) return []
  return steps.flatMap((step) => {
    if (typeof step !== 'object' || step === null) return []
    const raw = step as Record<string, unknown>
    if (typeof raw.entity !== 'string' || typeof raw.action !== 'string') return []
    return [{ entity: raw.entity, action: raw.action, name: typeof raw.name === 'string' ? raw.name : undefined }]
  })
}

export interface GuestsFeature { wifi?: string; pairdrop?: string; text?: string }

export function guestsOf(feature: unknown): GuestsFeature | null {
  if (typeof feature !== 'object' || feature === null) return null
  const raw = feature as Record<string, unknown>
  const pick = (key: string) => (typeof raw[key] === 'string' && raw[key] ? (raw[key] as string) : undefined)
  return { wifi: pick('wifi'), pairdrop: pick('pairdrop'), text: pick('text') }
}
