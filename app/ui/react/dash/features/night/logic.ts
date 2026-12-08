// Pure rules of the `night` feature: its configuration and when it is night.
// The clock window is `inTimeWindow` of lib/format.
import { inTimeWindow } from '../../../lib/format'

export interface NightValueConfig { entity: string; icon: string; label?: string }
export interface NightConfig {
  /** night while this entity is on */
  modeEntity?: string
  /** …or while the house mode is one of these options */
  systemModes: string[]
  start?: string
  end?: string
  /** Fully Kiosk brightness while the night view shows */
  brightness: number
  /** seconds the page stays up after a touch or motion */
  wakeSeconds: number
  values: NightValueConfig[]
}

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)
const text = (v: unknown): string | undefined => (typeof v === 'string' && v ? v : undefined)
const whole = (v: unknown, fallback: number): number => (typeof v === 'number' && Number.isFinite(v) ? v : fallback)

/** The `night` block of `dashboard.features` (defaults filled in), or null when the dashboard has none. */
export function readNight(features: Record<string, unknown>): NightConfig | null {
  const raw = features.night
  if (!isRecord(raw)) return null
  return {
    modeEntity: text(raw.mode_entity),
    systemModes: Array.isArray(raw.system_modes) ? raw.system_modes.filter((m): m is string => typeof m === 'string') : [],
    start: text(raw.start),
    end: text(raw.end),
    brightness: whole(raw.brightness, 2),
    wakeSeconds: whole(raw.wake_seconds, 30),
    values: (Array.isArray(raw.values) ? raw.values.filter(isRecord) : [])
      .filter((v) => text(v.entity))
      .slice(0, 3)
      .map((v) => ({ entity: String(v.entity), icon: text(v.icon) ?? 'info', label: text(v.label) })),
  }
}

export interface NightInputs {
  /** state of the helper entity (`mode_entity`) */
  helper: string | undefined
  /** state of the house-mode select */
  houseMode: string | undefined
  now: Date
}

/** Night: the helper is on, or the house mode is one of `system_modes`, or the local time is inside the window. */
export function nightActive(config: NightConfig, input: NightInputs): boolean {
  if (input.helper === 'on') return true
  if (input.houseMode !== undefined && config.systemModes.includes(input.houseMode)) return true
  return inTimeWindow(config.start, config.end, input.now)
}

// Jarvis keeps listening behind the night view; the footer says whether it does.
const LISTENING = new Set(['idle', 'listening', 'recording', 'thinking', 'speaking'])

export interface JarvisLineInput { phase: string; muted: boolean; followup: boolean }

/** Whether the satellite is live and the locale key of its one-line state. */
export function jarvisLine(view: JarvisLineInput): { live: boolean; key: string } {
  const live = LISTENING.has(view.phase) && !view.muted
  if (view.muted && view.phase !== 'off' && view.phase !== 'error') return { live, key: 'jarvis.state.muted' }
  if (!live) return { live, key: 'jarvis.offline' }
  return { live, key: `jarvis.state.${view.followup && view.phase === 'listening' ? 'followup' : view.phase}` }
}
