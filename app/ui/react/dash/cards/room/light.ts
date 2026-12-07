// Pure helpers of the light controls: what a lamp can do, how its colour
// reads, how a finger on the dimmer becomes a percentage. No React.
import type { EntityState } from '../../types'

export const TEMPERATURES: { kelvin: number; color: string; label: string }[] = [
  { kelvin: 2700, color: '#ffd9a0', label: 'light.warm' },
  { kelvin: 4000, color: '#fff3e0', label: 'light.neutral' },
  { kelvin: 6500, color: '#e6efff', label: 'light.cool' },
]

export const PRESETS: { rgb: [number, number, number]; label: string }[] = [
  { rgb: [255, 59, 48], label: 'light.colors.red' },
  { rgb: [255, 149, 0], label: 'light.colors.orange' },
  { rgb: [255, 214, 10], label: 'light.colors.yellow' },
  { rgb: [52, 199, 89], label: 'light.colors.green' },
  { rgb: [10, 132, 255], label: 'light.colors.blue' },
  { rgb: [191, 90, 242], label: 'light.colors.purple' },
]

export const COLOR_MODES: readonly string[] = ['hs', 'rgb', 'rgbw', 'rgbww', 'xy']
/** Wait this long after the last wheel movement before the lamp is told. */
export const WHEEL_COMMIT_MS = 350
/** A white swatch counts as selected within this many kelvin. */
export const KELVIN_TOLERANCE = 350

export interface LightCaps {
  dim: boolean
  temp: boolean
  color: boolean
}

export function lightCaps(state: EntityState | undefined): LightCaps {
  const modes = Array.isArray(state?.a.supported_color_modes) ? (state!.a.supported_color_modes as unknown[]) : []
  return {
    dim: modes.some((mode) => mode !== 'onoff'),
    temp: modes.includes('color_temp'),
    color: modes.some((mode) => COLOR_MODES.includes(mode as string)),
  }
}

export type Rgb = [number, number, number]

/** The lamp's colour when it is on in a colour mode, else null (white light). */
export function lampRgb(state: EntityState | undefined): Rgb | null {
  const rgb = state?.a.rgb_color
  if (state?.s !== 'on' || !COLOR_MODES.includes(state.a.color_mode as string) || !Array.isArray(rgb) || rgb.length !== 3) return null
  return rgb.map((value) => Math.max(0, Math.min(255, Number(value) || 0))) as Rgb
}

/** The colour temperature of a lamp that is on in white mode, else null. */
export function lampKelvin(state: EntityState | undefined): number | null {
  return state?.s === 'on' && state.a.color_mode === 'color_temp' && typeof state.a.color_temp_kelvin === 'number' ? state.a.color_temp_kelvin : null
}

export const swatchActive = (kelvin: number | null, swatch: number): boolean => kelvin !== null && Math.abs(kelvin - swatch) < KELVIN_TOLERANCE

/** HSV → rgb for a wheel position, 0-255 each (h 0-360, s and v 0-100). */
export function hsvToRgb(h: number, s: number, v: number): Rgb {
  const sat = Math.max(0, Math.min(100, s)) / 100
  const val = Math.max(0, Math.min(100, v)) / 100
  const hue = ((h % 360) + 360) % 360
  const f = (n: number) => {
    const k = (n + hue / 60) % 6
    return val - val * sat * Math.max(0, Math.min(k, 4 - k, 1))
  }
  return [Math.round(f(5) * 255), Math.round(f(3) * 255), Math.round(f(1) * 255)]
}

/** rgb (0-255) → hsv (h 0-360, s and v 0-100). */
export function rgbToHsv(r: number, g: number, b: number): { h: number; s: number; v: number } {
  const [rn, gn, bn] = [r, g, b].map((c) => Math.max(0, Math.min(255, c)) / 255)
  const max = Math.max(rn, gn, bn)
  const min = Math.min(rn, gn, bn)
  const d = max - min
  let h = 0
  if (d !== 0) {
    if (max === rn) h = ((gn - bn) / d) % 6
    else if (max === gn) h = (bn - rn) / d + 2
    else h = (rn - gn) / d + 4
  }
  return { h: Math.round(((h * 60) + 360) % 360), s: Math.round(max === 0 ? 0 : (d / max) * 100), v: Math.round(max * 100) }
}

/** The dimmer: the finger's vertical position on the track → 0-100 (bottom 0, top 100). */
export function pctFromTrack(clientY: number, rect: { top: number; bottom: number; height: number }): number {
  if (rect.height <= 0) return 0
  return Math.round(Math.min(1, Math.max(0, (rect.bottom - clientY) / rect.height)) * 100)
}

/** Arrow keys move the dimmer in steps of 10; other keys return 0. */
export function keyStep(key: string): number {
  return key === 'ArrowUp' || key === 'ArrowRight' ? 10 : key === 'ArrowDown' || key === 'ArrowLeft' ? -10 : 0
}

/** What a released dimmer sends: 0 % switches off, anything else sets the brightness. */
export function dimmerCommit(pct: number): { action: 'turn_on' | 'turn_off'; data: Record<string, unknown> } {
  return pct <= 0 ? { action: 'turn_off', data: {} } : { action: 'turn_on', data: { brightness_pct: Math.min(100, Math.round(pct)) } }
}

/** The status line of a lamp in the popup (words are keys of the namespace; kelvin is passed on). */
export function lampStatus(state: EntityState | undefined, dead: boolean): { key: string; kelvin?: number } {
  if (dead) return { key: 'state.unavailable' }
  if (state?.s !== 'on') return { key: 'state.off' }
  if (lampRgb(state)) return { key: 'light.color' }
  const kelvin = lampKelvin(state)
  return kelvin ? { key: 'light.kelvin', kelvin } : { key: 'state.on' }
}
