// `room` — one room tile (lit state, presence, temperature, lock marker) and
// its popup. The tile is its own surface (`chrome: false`); a tap opens the
// popup in the shared Sheet, the round icon switches the room's light.
//
// `openRoom(config)` opens the popup of any room card, also one that is
// `hidden` (not on the page): other cards use it to jump to a room.
import React from 'react'
import { Icon } from '../icons'
import type { CardDefinition, CardProps, DashboardApi } from '../contract'
import { brightnessPercent, isUnavailable } from '../format'
import { call, canDo, openSheet, useBusy, useEntity, useLinkOpen } from '../hostApi'
import type { CardConfig } from '../types'
import { useWords } from '../useWords'
import { num } from '../../lib/format'
import schema, { attributesOf } from './schemas'
import { RoomPopup } from './room/Popup'
import { roomOf } from './room/config'
import type { RoomSettings } from './room/config'
import { tileStatus } from './room/devices'

/**
 * Open the popup of a room card. `dashboard` (optional) lets the popup find the
 * mode helper that highlights the room's scenes; without it the scenes work
 * but none is highlighted.
 */
export function openRoom(config: CardConfig, dashboard?: DashboardApi): void {
  const room = roomOf(config)
  const readonly = config.readonly === true || (dashboard ? !dashboard.canControl : false)
  openSheet(() => <RoomPopup room={room} dashboard={dashboard} readonly={readonly} />)
}

/** "21,4° · 46 %" from the room's temperature and humidity sensors. */
function Climate({ temperature, humidity }: { temperature?: string; humidity?: string }) {
  const { lang } = useWords()
  const temp = useEntity(temperature)
  const hum = useEntity(humidity)
  const parts: string[] = []
  const t1 = isUnavailable(temp) ? null : num(temp!.s, lang, 1)
  const h1 = isUnavailable(hum) ? null : num(hum!.s, lang)
  if (t1 !== null) parts.push(`${t1}°`)
  if (h1 !== null) parts.push(`${h1} %`)
  return parts.length ? <span className="ed-num ed-clip ed-live">{parts.join(' · ')}</span> : null
}

function PresenceDot({ entity }: { entity: string }) {
  const { t } = useWords()
  const state = useEntity(entity)
  return state?.s === 'on' ? <span className="ed-roompres ed-live" role="img" aria-label={t('tile.presence')} /> : null
}

/** The light automation is off: the light stays as it was set. */
function ManualHint({ entity }: { entity: string }) {
  const { t } = useWords()
  const state = useEntity(entity)
  if (isUnavailable(state) || state?.s === 'on') return null
  return <span className="ed-roommanual ed-live"><Icon name="lightbulb" size={14} />{t('auto.manual_short')}</span>
}

function Room({ config, dashboard, readonly }: CardProps) {
  const { t } = useWords()
  const room: RoomSettings = React.useMemo(() => roomOf(config), [config])
  const light = useEntity(room.light)
  const busy = useBusy(room.light)
  const linkOpen = useLinkOpen()
  const dead = !!room.light && isUnavailable(light)
  const on = light?.s === 'on'
  const locked = room.readonly || room.confirm
  const status = tileStatus(!!room.light, dead, on, brightnessPercent(light))
  const action = on ? 'turn_off' : 'turn_on'
  const switchable = !readonly && linkOpen && !!room.light && !dead && canDo(room.light, action)
  return (
    <div className={`ed-room${on ? ' is-lit' : ''}${dead ? ' is-bad' : ''}${locked ? ' is-lock' : ''}`}>
      <button type="button" className="ed-room__open" onClick={() => openRoom(config, dashboard)} aria-label={t('tile.open', { name: room.name })} />
      <button
        type="button"
        className={`ed-room__ic ed-live${busy ? ' ed-busy' : ''}`}
        disabled={!switchable}
        aria-pressed={room.light ? on : undefined}
        aria-label={t(on ? 'tile.switch_off' : 'tile.switch_on', { name: room.name })}
        onClick={() => room.light && void call(room.light, action)}
      >
        <Icon name={dead ? 'error' : room.icon} size={24} />
      </button>
      <h3 className="ed-room__name ed-clip">{room.name}</h3>
      <div className="ed-room__st ed-clip ed-num ed-live">{t(status.key, { pct: status.pct })}</div>
      {room.presence && <PresenceDot entity={room.presence} />}
      <div className="ed-room__ft">
        {locked && <Icon name="lock" size={15} />}
        {room.readonly ? <span className="ed-clip">{t('tile.readonly')}</span> : room.confirm ? <span className="ed-clip">{t('tile.confirm')}</span> : null}
        {room.auto_light && <ManualHint entity={room.auto_light} />}
        <Climate temperature={room.temperature} humidity={room.humidity} />
      </div>
    </div>
  )
}

export const room: CardDefinition = {
  component: Room,
  schema: schema('room'),
  attributes: attributesOf('room'),
  chrome: false,
  ownTitle: true,
  size: () => ({ columns: 3, rows: 2 }),
}
