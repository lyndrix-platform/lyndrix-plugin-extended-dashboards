// The smaller parts of the popup: lamp / socket tiles, scenes, the light
// automation switch, sensor values and the status chips.
import React from 'react'
import { Icon } from '../../icons'
import { brightnessPercent, domainOf, isUnavailable, nameOf } from '../../format'
import { call, canDo, useBusy, useEntity, useLinkOpen } from '../../hostApi'
import { useTicking } from '../../ticker'
import { serverNow } from '../../store'
import { minutesSince, num } from '../../../lib/format'
import { useWords } from '../../useWords'
import type { RoomItem, RoomSettings, SceneItem, SensorItem, SensorKind } from './config'
import { motionText } from './devices'
import { lampRgb, lightCaps } from './light'

export function SwitchTile({ item, kind, selected, onTune, readonly }: {
  item: RoomItem
  kind: 'light' | 'switch'
  selected?: boolean
  onTune?: (entity: string) => void
  readonly: boolean
}) {
  const { t } = useWords()
  const state = useEntity(item.entity)
  const busy = useBusy(item.entity)
  const linkOpen = useLinkOpen()
  const dead = isUnavailable(state)
  const on = state?.s === 'on'
  const action = on ? 'turn_off' : 'turn_on'
  const pct = brightnessPercent(state)
  const rgb = lampRgb(state)
  const status = dead ? t('state.unavailable') : on ? (pct !== null ? `${pct} %` : t('state.on')) : t('state.off')
  const caps = lightCaps(state)
  // A lamp that can do more than on/off opens its own controls in the panel.
  const tunable = !!onTune && domainOf(item.entity) === 'light' && !dead && (caps.dim || caps.color)
  const name = item.name ?? nameOf(item.entity, state)
  return (
    <div className={`ed-roomltw${tunable ? ' has-tune' : ''}${selected ? ' is-sel' : ''}`}>
      <button
        type="button"
        className={`ed-roomlt ed-live${on ? ' is-on' : ''}${rgb ? ' is-rgb' : ''}${dead ? ' is-bad' : ''}${busy ? ' ed-busy' : ''}`}
        style={rgb ? ({ '--ed-room-glow': `rgb(${rgb.join(',')})` } as React.CSSProperties) : undefined}
        aria-pressed={on}
        disabled={readonly || !linkOpen || dead || !canDo(item.entity, action)}
        onClick={() => void call(item.entity, action)}
      >
        <Icon name={dead ? 'error' : item.icon ?? (kind === 'light' ? 'lightbulb' : 'outlet')} size={24} />
        <span className="ed-roomlt__txt ed-clip">
          <b className="ed-clip">{name}</b>
          <span className="ed-num ed-clip">{status}</span>
        </span>
      </button>
      {tunable && (
        <button type="button" className="ed-roomtune" aria-label={t('light.adjust', { name })} aria-pressed={!!selected} onClick={() => onTune!(item.entity)}>
          <Icon name="tune" size={20} />
        </button>
      )}
    </div>
  )
}

export function SceneChip({ scene, active, readonly }: { scene: SceneItem; active: boolean; readonly: boolean }) {
  const busy = useBusy(scene.entity)
  const linkOpen = useLinkOpen()
  const state = useEntity(scene.entity)
  return (
    <button
      type="button"
      className={`ed-roomscene ed-live${active ? ' is-on' : ''}${busy ? ' ed-busy' : ''}`}
      aria-pressed={active}
      disabled={readonly || !linkOpen || !canDo(scene.entity, 'turn_on')}
      onClick={() => void call(scene.entity, 'turn_on')}
    >
      <Icon name={scene.icon ?? 'light_mode'} size={20} />
      <span className="ed-clip">{scene.name ?? nameOf(scene.entity, state)}</span>
    </button>
  )
}

/**
 * Light automation of the room: "Automatik" lets motion switch the light,
 * "Dauerlicht" turns the automation off and the light on, so it stays on
 * (what used to take two steps in Home Assistant).
 */
export function AutoLight({ room, entity, readonly }: { room: RoomSettings; entity: string; readonly: boolean }) {
  const { t } = useWords()
  const state = useEntity(entity)
  const busy = useBusy(entity)
  const linkOpen = useLinkOpen()
  const dead = isUnavailable(state)
  const auto = state?.s === 'on'
  const manual = async () => {
    if (!(await call(entity, 'turn_off'))) return
    if (room.light && canDo(room.light, 'turn_on')) await call(room.light, 'turn_on')
  }
  const off = readonly || !linkOpen || dead
  return (
    <div className={`ed-roomauto ed-live${busy ? ' ed-busy' : ''}`} role="radiogroup" aria-label={t('auto.title')}>
      <button
        type="button"
        role="radio"
        aria-checked={!dead && auto}
        className={`ed-roomseg__b${!dead && auto ? ' is-on' : ''}`}
        disabled={off || !canDo(entity, 'turn_on')}
        onClick={() => !auto && void call(entity, 'turn_on')}
      >
        <Icon name="auto_mode" size={16} />{t('auto.auto')}
      </button>
      <button
        type="button"
        role="radio"
        aria-checked={!dead && !auto}
        className={`ed-roomseg__b${!dead && !auto ? ' is-on is-lamp' : ''}`}
        disabled={off || !canDo(entity, 'turn_off')}
        onClick={() => void manual()}
      >
        <Icon name="lightbulb" size={16} />{t('auto.manual')}
      </button>
    </div>
  )
}

const SENSOR_ICON: Record<SensorKind, string> = {
  temperature: 'thermostat', humidity: 'water_drop', window: 'window', door: 'door_front', motion: 'directions_walk', value: 'info',
}

export function SensorValue({ sensor }: { sensor: SensorItem }) {
  const { t, lang } = useWords()
  const state = useEntity(sensor.entity)
  // Only a motion sensor that is clear shows a relative time, so only that case needs the clock.
  const minutes = useTicking(() => (sensor.kind === 'motion' && state && state.s !== 'on' ? minutesSince(state.lc ?? null, serverNow()) ?? -1 : -1))
  let text: string
  if (isUnavailable(state)) text = '–'
  else if (sensor.kind === 'window' || sensor.kind === 'door') text = t(state!.s === 'on' ? 'sensor.open' : 'sensor.closed')
  else if (sensor.kind === 'motion') {
    if (state!.s === 'on') text = t('sensor.motion_now')
    else {
      const m = motionText(minutes)
      text = t(m.key, { count: m.count })
    }
  } else {
    const unit = typeof state!.a.unit_of_measurement === 'string' ? ` ${state!.a.unit_of_measurement}` : sensor.kind === 'humidity' ? ' %' : sensor.kind === 'temperature' ? ' °C' : ''
    const value = num(state!.s, lang, sensor.kind === 'temperature' ? 1 : 0)
    text = value !== null ? `${value}${unit}` : state!.s
  }
  return (
    <div className="ed-roomkv ed-live">
      <Icon name={sensor.icon ?? SENSOR_ICON[sensor.kind]} size={22} />
      <b className="ed-num ed-clip">{text}</b>
      <span className="ed-clip">{sensor.name ?? t(`sensor.kind.${sensor.kind}`)}</span>
    </div>
  )
}

/** Presence, temperature and humidity of the room, and why switching may be limited. */
export function StatusChips({ room }: { room: RoomSettings }) {
  const { t, lang } = useWords()
  const presence = useEntity(room.presence)
  const temperature = useEntity(room.temperature)
  const humidity = useEntity(room.humidity)
  const climate = [
    isUnavailable(temperature) ? null : `${num(temperature!.s, lang, 1)} °C`,
    isUnavailable(humidity) ? null : `${num(humidity!.s, lang)} %`,
  ].filter(Boolean)
  return (
    <>
      {presence?.s === 'on' && <span className="ed-roomchip is-live ed-live"><Icon name="sensors" size={16} />{t('room.presence')}</span>}
      {climate.length > 0 && <span className="ed-roomchip ed-num ed-live"><Icon name="thermostat" size={16} />{climate.join(' · ')}</span>}
      {room.readonly && <span className="ed-roomchip is-lock"><Icon name="lock" size={16} />{t('room.readonly')}</span>}
      {!room.readonly && room.confirm && <span className="ed-roomchip is-lock"><Icon name="lock" size={16} />{t('room.confirm')}</span>}
    </>
  )
}
