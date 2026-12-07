// `devices` — quick switches for single devices (sockets, lamps, helpers).
import React from 'react'
import type { CardDefinition, CardProps } from '../contract'
import { isUnavailable, nameOf } from '../format'
import { call, canDo, Icon, useBusy, useEntity, useLinkOpen } from '../hostApi'
import { useWords } from '../useWords'
import { refsOf, type Ref } from './house/logic'
import { CardHead } from './house/parts'
import schema from './schemas'

function DeviceButton({ device }: { device: Ref }) {
  const { t } = useWords()
  const state = useEntity(device.entity)
  const busy = useBusy(device.entity)
  const linkOpen = useLinkOpen()
  const down = isUnavailable(state)
  const on = state?.s === 'on'
  const action = on ? 'turn_off' : 'turn_on'
  const name = device.name ?? nameOf(device.entity, state)
  return (
    <button
      type="button"
      className={`ed-devices__b ed-hpress ed-live${on ? ' is-on' : ''}${down ? ' is-down' : ''}${busy ? ' ed-busy' : ''}`}
      aria-pressed={on}
      aria-label={down ? t('device.unavailable', { name }) : name}
      disabled={down || !linkOpen || !canDo(device.entity, action)}
      onClick={() => void call(device.entity, action)}
    >
      <Icon name={down ? 'error' : device.icon ?? 'power'} size={20} />
      <span className="ed-clip">{name}</span>
    </button>
  )
}

function Devices({ config }: CardProps) {
  const { t } = useWords()
  return (
    <div className="ed-devices">
      <CardHead icon="outlet" title={String(config.name ?? t('device.title'))} />
      <div className="ed-devices__grid">{refsOf(config.devices).map((device) => <DeviceButton key={device.entity} device={device} />)}</div>
    </div>
  )
}

export const devices: CardDefinition = {
  component: Devices,
  schema: schema('devices'),
  ownTitle: true,
  size: () => ({ columns: 4, rows: 2 }),
}
