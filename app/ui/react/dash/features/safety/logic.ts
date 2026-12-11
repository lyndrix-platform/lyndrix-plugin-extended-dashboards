// Pure rules of the `safety` feature: what the smoke detectors say and which
// windows and doors are open. No React, no stores: entity states come in
// through a `get` function so the rules are testable.
import type { EntityState } from '../../types'

export type SmokeLevel = 'fire' | 'problem' | 'ok' | 'none'
export type Get = (id: string) => EntityState | undefined

export interface SmokeDetector {
  entity: string
  name?: string
  /** id of a `room` card */
  room?: string
  /** further sensors of the detector that are on when something is wrong with it */
  problems: string[]
}
export interface Opening { entity: string; name?: string; icon?: string }
export interface SafetyConfig {
  alarm?: string
  smoke: SmokeDetector[]
  openings: Opening[]
}

const dead = (state: EntityState | undefined): boolean => !state || state.s === 'unavailable' || state.s === 'unknown'

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)
const text = (v: unknown): string | undefined => (typeof v === 'string' && v ? v : undefined)

/** The `safety` block of `dashboard.features`, or null when the dashboard has none. Tolerates a malformed block. */
export function readSafety(features: Record<string, unknown>): SafetyConfig | null {
  const raw = features.safety
  if (!isRecord(raw)) return null
  const list = (value: unknown): Record<string, unknown>[] => (Array.isArray(value) ? value.filter(isRecord) : [])
  return {
    alarm: text(raw.alarm),
    smoke: list(raw.smoke)
      .filter((d) => text(d.entity))
      .map((d) => ({
        entity: String(d.entity),
        name: text(d.name),
        room: text(d.room),
        problems: Array.isArray(d.problems) ? d.problems.filter((p): p is string => typeof p === 'string') : [],
      })),
    openings: list(raw.openings)
      .filter((o) => text(o.entity))
      .map((o) => ({ entity: String(o.entity), name: text(o.name), icon: text(o.icon) })),
  }
}

/** A problem sensor reports trouble when on, except a connectivity sensor, which is on while all is well. */
export function problemActive(state: EntityState | undefined): boolean {
  if (dead(state)) return false
  return state!.a.device_class === 'connectivity' ? state!.s === 'off' : state!.s === 'on'
}

/** Smoke outranks everything; a detector that cannot be reached, or reports trouble, is a problem. */
export function detectorLevel(detector: SmokeDetector, get: Get): Exclude<SmokeLevel, 'none'> {
  const main = get(detector.entity)
  if (main?.s === 'on') return 'fire'
  if (dead(main) || detector.problems.some((id) => problemActive(get(id)))) return 'problem'
  return 'ok'
}

export type DetectorRow = 'fire' | 'offline' | 'problem' | 'partly_unknown' | 'ok'

/**
 * What a detector's row says. `partly_unknown`: a problem sensor that is not
 * there to be read (unavailable, unknown, missing) raises no level, since a wall
 * must not warn for ever about it, but the detector is not called all fine.
 */
export function detectorRow(detector: SmokeDetector, get: Get): DetectorRow {
  const level = detectorLevel(detector, get)
  if (level === 'fire') return 'fire'
  if (dead(get(detector.entity))) return 'offline'
  if (level === 'problem') return 'problem'
  return detector.problems.some((id) => dead(get(id))) ? 'partly_unknown' : 'ok'
}

/** The worst of several levels; `none` when there are no detectors. */
export function worstLevel(levels: readonly SmokeLevel[]): SmokeLevel {
  const real = levels.filter((level) => level !== 'none')
  if (!real.length) return 'none'
  return real.includes('fire') ? 'fire' : real.includes('problem') ? 'problem' : 'ok'
}

export const smokeLevel = (smoke: readonly SmokeDetector[], get: Get): SmokeLevel => worstLevel(smoke.map((d) => detectorLevel(d, get)))

/** Every entity the smoke rules read. */
export const smokeIds = (smoke: readonly SmokeDetector[]): string[] => smoke.flatMap((d) => [d.entity, ...d.problems])

/**
 * Detectors that report smoke right now, with the moment each went off
 * ("id@lc|…"). The key changes when a detector goes off again, so a dismissed
 * alarm comes back for a new trigger and not for the old one.
 */
export function firingKey(smoke: readonly SmokeDetector[], get: Get): string {
  return smoke
    .filter((d) => get(d.entity)?.s === 'on')
    .map((d) => `${d.entity}@${get(d.entity)?.lc ?? 0}`)
    .join('|')
}

/** The detector ids in a `firingKey`. */
export const firingIds = (key: string): string[] => (key ? key.split('|').map((item) => item.slice(0, item.lastIndexOf('@'))) : [])

/** Open, closed, or not known: a sensor that is unavailable/unknown, or an entity the store does not have, is NOT closed. */
export type OpeningState = 'open' | 'closed' | 'unknown'

export function openingState(state: EntityState | undefined): OpeningState {
  if (!state) return 'unknown'
  if (state.s === 'on') return 'open'
  if (state.s === 'off') return 'closed'
  return 'unknown'
}

/** The openings in each state that needs attention, in configured order. */
export interface OpeningsCheck { open: string[]; unknown: string[] }

export function checkOpenings(openings: readonly Opening[], get: Get): OpeningsCheck {
  const out: OpeningsCheck = { open: [], unknown: [] }
  for (const o of openings) {
    const state = openingState(get(o.entity))
    if (state === 'open') out.open.push(o.entity)
    else if (state === 'unknown') out.unknown.push(o.entity)
  }
  return out
}

/** Ids of the openings that are open (on), in configured order. Unknown ones are not in here: see `checkOpenings`. */
export const openIds = (openings: readonly Opening[], get: Get): string[] => checkOpenings(openings, get).open
