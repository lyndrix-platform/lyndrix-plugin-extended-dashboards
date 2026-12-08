// A room card's configuration as the popup and the tile read it: every list
// present (never undefined), entries with an entity only. Pure.
import type { CardConfig } from '../../types'

export type SensorKind = 'temperature' | 'humidity' | 'window' | 'door' | 'motion' | 'value'

export interface RoomItem {
  entity: string
  name?: string
  icon?: string
}
export interface SceneItem extends RoomItem {
  /** the house-mode option this scene belongs to */
  mode?: string
}
export interface SensorItem extends RoomItem {
  kind: SensorKind
}

export interface RoomSettings {
  id: string
  name: string
  icon: string
  light?: string
  presence?: string
  auto_light?: string
  climate?: string
  temperature?: string
  humidity?: string
  media?: string
  lights: RoomItem[]
  switches: RoomItem[]
  scenes: SceneItem[]
  covers: RoomItem[]
  sensors: SensorItem[]
  readonly: boolean
  confirm: boolean
}

const SENSOR_KINDS: readonly string[] = ['temperature', 'humidity', 'window', 'door', 'motion', 'value']
const text = (value: unknown): string | undefined => (typeof value === 'string' && value ? value : undefined)

function items<T extends RoomItem>(value: unknown, extra: (raw: Record<string, unknown>) => Omit<T, keyof RoomItem>): T[] {
  if (!Array.isArray(value)) return []
  const out: T[] = []
  for (const raw of value as Record<string, unknown>[]) {
    const entity = text(raw?.entity)
    if (entity) out.push({ entity, name: text(raw.name), icon: text(raw.icon), ...extra(raw) } as T)
  }
  return out
}

export function roomOf(config: CardConfig): RoomSettings {
  return {
    id: config.id,
    name: text(config.name) ?? config.id,
    icon: text(config.icon) ?? 'meeting_room',
    light: text(config.light),
    presence: text(config.presence),
    auto_light: text(config.auto_light),
    climate: text(config.climate),
    temperature: text(config.temperature),
    humidity: text(config.humidity),
    media: text(config.media),
    lights: items<RoomItem>(config.lights, () => ({})),
    switches: items<RoomItem>(config.switches, () => ({})),
    scenes: items<SceneItem>(config.scenes, (raw) => ({ mode: text(raw.mode) })),
    covers: items<RoomItem>(config.covers, () => ({})),
    sensors: items<SensorItem>(config.sensors, (raw) => ({
      kind: (SENSOR_KINDS.includes(raw.kind as string) ? raw.kind : 'value') as SensorKind,
    })),
    readonly: config.readonly === true,
    confirm: config.confirm === true,
  }
}

/** The value row of the popup: the room's own climate sensors first, then the listed ones, at most four. */
export function valueSensors(room: RoomSettings): SensorItem[] {
  return [
    ...(room.temperature ? [{ entity: room.temperature, kind: 'temperature' as const }] : []),
    ...(room.humidity ? [{ entity: room.humidity, kind: 'humidity' as const }] : []),
    ...room.sensors.filter((sensor) => sensor.entity !== room.temperature && sensor.entity !== room.humidity),
  ].slice(0, 4)
}

/** Does the room have anything for the middle column of the popup? */
export function hasMiddle(room: RoomSettings, switchables: number): boolean {
  return switchables > 0 || !!room.climate || !!room.media || valueSensors(room).length > 0 || room.scenes.length > 0
}
