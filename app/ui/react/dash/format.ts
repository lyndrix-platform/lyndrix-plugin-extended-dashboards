// How an entity state reads on a card: one place, so the sensor card, the
// entities list and the more-info dialog never disagree. Pure: translation is
// passed in as `words`, which returns undefined for a key with no text.
import type { EntityState } from './types'

export type Tone = 'on' | 'off' | 'ok' | 'alert' | 'unavailable' | 'missing' | 'neutral'
export type Words = (key: string) => string | undefined

export interface Described {
  /** the value as text ("21,5", "offen", "–") */
  text: string
  unit: string | null
  tone: Tone
  /** a number (large figures) rather than a word (smaller, it may be long) */
  numeric: boolean
}

/** `demo/light.kitchen` → `light` */
export function domainOf(id: string): string {
  const bare = id.includes('/') ? id.slice(id.indexOf('/') + 1) : id
  return bare.split('.')[0] ?? ''
}

/** `demo/light.kitchen_ceiling` → `kitchen_ceiling` */
export function objectIdOf(id: string): string {
  const bare = id.includes('/') ? id.slice(id.indexOf('/') + 1) : id
  return bare.includes('.') ? bare.slice(bare.indexOf('.') + 1) : bare
}

/** The entity's own name: friendly_name, else the object id read as words. */
export function nameOf(id: string, state: EntityState | undefined): string {
  const friendly = state?.a.friendly_name
  if (typeof friendly === 'string' && friendly.trim()) return friendly.trim()
  const words = objectIdOf(id).replace(/_/g, ' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

export const isUnavailable = (state: EntityState | undefined): boolean =>
  !state || state.s === 'unavailable' || state.s === 'unknown'

/** Classes where "on" is a problem, not just a fact (and "off" is all well). */
const ALERT_CLASSES = new Set(['smoke', 'gas', 'moisture', 'problem', 'safety', 'tamper', 'carbon_monoxide', 'cold', 'heat', 'battery'])
/** Classes where it is the other way round: the sensor is on while all is well. */
// `healthy` is not a Home Assistant class: an author sets it on an `entities` row for
// a sensor that is on while its thing is fine ("pool healthy", "service up").
const FINE_WHEN_ON = new Set(['connectivity', 'healthy'])

/** Tone of a binary sensor: the green/red of the old admin groups for sensors with a good and a bad side. */
export function binaryTone(state: 'on' | 'off', deviceClass: string | null): Tone {
  if (deviceClass && ALERT_CLASSES.has(deviceClass)) return state === 'on' ? 'alert' : 'ok'
  if (deviceClass && FINE_WHEN_ON.has(deviceClass)) return state === 'on' ? 'ok' : 'alert'
  return state === 'on' ? 'on' : 'off'
}

const decimalsOf = (raw: string): number => {
  const dot = raw.indexOf('.')
  return dot === -1 ? 0 : Math.min(raw.length - dot - 1, 3)
}

const NUMERIC = /^-?\d+(\.\d+)?$/

/** The class to show an entity as: the author's (card config, display only) replaces the entity's own. */
const classOf = (state: EntityState | undefined, override?: string | null): string | null =>
  typeof override === 'string' && override ? override : typeof state?.a.device_class === 'string' ? state.a.device_class : null

/**
 * `deviceClass` is the author's override (the `entities` row field of the same
 * name). A class this file does not know reads like no class at all.
 */
export function describeState(id: string, state: EntityState | undefined, words: Words, lang: string, deviceClassOverride?: string | null): Described {
  if (!state) return { text: '–', unit: null, tone: 'missing', numeric: false }
  const unitRaw = state.a.unit_of_measurement
  const unit = typeof unitRaw === 'string' && unitRaw ? unitRaw : null
  if (state.s === 'unavailable') return { text: words('dash.state.unavailable') ?? 'unavailable', unit: null, tone: 'unavailable', numeric: false }
  if (state.s === 'unknown') return { text: words('dash.state.unknown') ?? 'unknown', unit: null, tone: 'unavailable', numeric: false }

  const domain = domainOf(id)
  const deviceClass = classOf(state, deviceClassOverride)

  if (domain === 'binary_sensor' && (state.s === 'on' || state.s === 'off')) {
    const text = (deviceClass && words(`dash.binary.${deviceClass}.${state.s}`)) || words(`dash.state.${state.s}`) || state.s
    const tone = binaryTone(state.s, deviceClass)
    return { text, unit: null, tone, numeric: false }
  }
  if (NUMERIC.test(state.s) && domain !== 'light' && domain !== 'switch') {
    const digits = decimalsOf(state.s)
    const text = new Intl.NumberFormat(lang, { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(Number(state.s))
    return { text, unit, tone: 'neutral', numeric: true }
  }
  if ((deviceClass === 'timestamp' || deviceClass === 'date') && !Number.isNaN(Date.parse(state.s))) {
    const options: Intl.DateTimeFormatOptions = deviceClass === 'date' ? { dateStyle: 'medium' } : { dateStyle: 'medium', timeStyle: 'short' }
    return { text: new Intl.DateTimeFormat(lang, options).format(new Date(state.s)), unit: null, tone: 'neutral', numeric: false }
  }
  const word = words(`dash.state.${state.s}`)
  const tone: Tone = state.s === 'on' || state.s === 'open' || state.s === 'unlocked' || state.s === 'playing' ? 'on' : state.s === 'off' || state.s === 'closed' || state.s === 'locked' ? 'off' : 'neutral'
  return { text: word ?? state.s, unit, tone, numeric: false }
}

/** A sensible icon (Material-Symbol name) when the card config names none. */
export function defaultIcon(id: string, state: EntityState | undefined, deviceClassOverride?: string | null): string {
  const dc = classOf(state, deviceClassOverride) ?? ''
  const byClass: Record<string, string> = {
    temperature: 'thermostat', humidity: 'water_drop', moisture: 'water_drop', power: 'bolt', energy: 'bolt', voltage: 'bolt',
    current: 'bolt', door: 'door_open', garage_door: 'garage', window: 'window', opening: 'door_open', motion: 'directions_walk',
    occupancy: 'directions_walk', presence: 'groups', smoke: 'local_fire_department', timestamp: 'calendar_month', date: 'calendar_month',
    connectivity: 'wifi', lock: 'lock',
  }
  if (dc && byClass[dc]) return byClass[dc]
  const byDomain: Record<string, string> = {
    light: 'lightbulb', switch: 'power', input_boolean: 'power', cover: 'blinds', person: 'groups', device_tracker: 'groups',
    climate: 'thermostat', media_player: 'speaker', lock: 'lock', fan: 'mode_fan', vacuum: 'vacuum', weather: 'cloud',
    sensor: 'sensors', binary_sensor: 'sensors', scene: 'auto_mode', alarm_control_panel: 'shield',
  }
  return byDomain[domainOf(id)] ?? 'circle'
}

/** Does this light accept a brightness (anything but plain on/off)? */
export function supportsBrightness(state: EntityState | undefined): boolean {
  if (!state) return false
  if (typeof state.a.brightness === 'number') return true
  const modes = state.a.supported_color_modes
  return Array.isArray(modes) && modes.some((mode) => mode !== 'onoff')
}

/** Brightness attribute (0–255) → percent, at least 1 for a light that is on. */
export function brightnessPercent(state: EntityState | undefined): number | null {
  const raw = state?.a.brightness
  return typeof raw === 'number' ? Math.max(1, Math.min(100, Math.round((raw / 255) * 100))) : null
}
