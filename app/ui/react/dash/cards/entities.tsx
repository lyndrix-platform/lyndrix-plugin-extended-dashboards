// `entities` — a titled list of entities with their values. Display only; a
// row opens the more-info dialog.
import React from 'react'
import { Icon } from '../icons'
import type { CardDefinition, CardProps } from '../contract'
import { defaultIcon, describeState, nameOf } from '../format'
import { openMore, useEntities } from '../hostApi'
import { useWords } from '../useWords'
import schema from './schemas'

interface Row { entity: string; name?: string; icon?: string; device_class?: string }

function Entities({ config }: CardProps) {
  const rows = (Array.isArray(config.entities) ? config.entities : []) as Row[]
  const states = useEntities(rows.map((row) => row.entity))
  const { t, lang, words } = useWords()
  const title = typeof config.title === 'string' && config.title ? config.title : config.name
  const icon = typeof config.icon === 'string' ? config.icon : undefined
  return (
    <div className="ed-entities">
      {title && (
        <h3 className="ed-card__title ed-clip">
          {icon && <Icon name={icon} size={16} />}
          <span className="ed-clip">{title}</span>
        </h3>
      )}
      <ul className="ed-rows">
        {rows.map((row) => {
          const state = states[row.entity]
          const shown = describeState(row.entity, state, words, lang, row.device_class)
          const name = row.name ?? nameOf(row.entity, state)
          return (
            <li key={row.entity}>
              <button type="button" className="ed-tap ed-row" onClick={() => openMore(row.entity, row.name)} aria-label={t('dash.sensor.open', { name })}>
                <Icon name={row.icon || defaultIcon(row.entity, state, row.device_class)} size={18} />
                <span className="ed-row__name ed-clip">{name}</span>
                <span className={`ed-row__value ed-num ed-tone--${shown.tone}`}>
                  <span className="ed-clip">{shown.text}</span>
                  {shown.unit && <small>{shown.unit}</small>}
                </span>
              </button>
            </li>
          )
        })}
      </ul>
    </div>
  )
}

export const entities: CardDefinition = {
  component: Entities,
  schema: schema('entities'),
  ownTitle: true,
  // title row ≈ 32 px, rows 40 px, frame padding 28 px; a grid row is 56 + 12 px
  size: (config) => ({ columns: 4, rows: Math.min(10, Math.max(2, Math.ceil((60 + 44 * (Array.isArray(config.entities) ? config.entities.length : 1)) / 68))) }),
}
