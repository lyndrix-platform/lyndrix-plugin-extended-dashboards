// `sensor` — one value with its unit; on/off sensors read as words.
import React from 'react'
import { Icon } from '../icons'
import type { CardDefinition, CardProps } from '../contract'
import { defaultIcon, describeState, nameOf } from '../format'
import { openMore } from '../hostApi'
import { useEntity } from '../store'
import { useWords } from '../useWords'
import schema from './schemas'

function Sensor({ config }: CardProps) {
  const id = String(config.entity)
  const state = useEntity(id)
  const { t, lang, words } = useWords()
  const shown = describeState(id, state, words, lang)
  const name = config.name ?? nameOf(id, state)
  const icon = typeof config.icon === 'string' && config.icon ? config.icon : defaultIcon(id, state)
  return (
    <button type="button" className="ed-tap ed-sensor" onClick={() => openMore(id, config.name)} aria-label={t('dash.sensor.open', { name })}>
      <span className="ed-sensor__head"><Icon name={icon} size={18} /><span className="ed-clip">{String(name)}</span></span>
      <span className={`ed-sensor__value ed-num ed-tone--${shown.tone}${shown.numeric ? '' : ' ed-sensor__value--text'}`}>
        <span className="ed-clip">{shown.text}</span>
        {shown.unit && <small>{shown.unit}</small>}
      </span>
    </button>
  )
}

export const sensor: CardDefinition = { component: Sensor, schema: schema('sensor'), ownTitle: true, size: () => ({ columns: 3, rows: 2 }) }
