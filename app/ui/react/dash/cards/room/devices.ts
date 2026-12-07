// Pure helpers of the device rows of the popup (thermostat, covers, sensors).
import type { EntityState } from '../../types'

/** The target temperature after a step, kept inside the thermostat's range and on its step grid. */
export function targetStep(target: number, delta: number, step: number, min: number, max: number): number {
  const next = Math.round(Math.min(max, Math.max(min, target + delta)) / step) * step
  return Number(Math.min(max, Math.max(min, next)).toFixed(1))
}

export interface CoverView {
  /** how far the cover is closed, 0-100 */
  closedPct: number
  /** key of the status text (`cover.open`, …) and its percentage parameter */
  status: { key: string; pct?: number }
}

/** A cover's position and status words, from `current_position` (100 = open), else from the state. */
export function coverView(state: EntityState | undefined, dead: boolean): CoverView {
  const position = typeof state?.a.current_position === 'number' ? state.a.current_position : state?.s === 'closed' ? 0 : 100
  const closedPct = Math.max(0, Math.min(100, 100 - position))
  if (dead) return { closedPct, status: { key: 'state.unavailable' } }
  if (state!.s === 'opening') return { closedPct, status: { key: 'cover.opening' } }
  if (state!.s === 'closing') return { closedPct, status: { key: 'cover.closing' } }
  if (closedPct === 0) return { closedPct, status: { key: 'cover.open' } }
  if (closedPct === 100) return { closedPct, status: { key: 'cover.closed' } }
  return { closedPct, status: { key: 'cover.closed_pct', pct: closedPct } }
}

/** The status line of the tile: the light group's state, or why there is none. */
export function tileStatus(hasLight: boolean, dead: boolean, on: boolean, pct: number | null): { key: string; pct?: number } {
  if (!hasLight) return { key: 'tile.no_light' }
  if (dead) return { key: 'state.unavailable' }
  if (on) return pct !== null ? { key: 'tile.on_pct', pct } : { key: 'state.on' }
  return { key: 'state.off' }
}

/** "5 min ago" style of a motion sensor that is clear: minutes since it last changed, -1 when unknown. */
export function motionText(minutes: number): { key: string; count?: number } {
  if (minutes < 0) return { key: 'sensor.clear' }
  if (minutes < 1) return { key: 'sensor.just_now' }
  if (minutes < 90) return { key: 'sensor.minutes_ago', count: minutes }
  return { key: 'sensor.hours_ago', count: Math.round(minutes / 60) }
}
