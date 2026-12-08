// `weather` — icon and temperature of a header. Bare (no frame). The sky is the
// icon; the word is for screen readers (a header has no room for it).
import React from 'react'
import { num } from '../../lib/format'
import { weatherIcon } from '../../lib/icons'
import type { CardDefinition, CardProps } from '../contract'
import { isUnavailable } from '../format'
import { Icon } from '../icons'
import { useEntity } from '../store'
import { useWords } from '../useWords'
import schema, { attributesOf } from './schemas'

function Weather({ config }: CardProps) {
  const { t, lang } = useWords()
  const state = useEntity(String(config.entity))
  if (isUnavailable(state)) return null
  const temperature = num(state!.a.temperature, lang)
  return (
    <div className="ed-wx">
      <Icon name={weatherIcon(state!.s)} size={26} />
      {temperature !== null && <b className="ed-num">{temperature}°</b>}
      <span className="ed-wx__sr">{t(`weather.${state!.s}`, { defaultValue: state!.s })}</span>
    </div>
  )
}

export const weather: CardDefinition = {
  component: Weather,
  schema: schema('weather'),
  attributes: attributesOf('weather'),
  chrome: false,
  size: () => ({ columns: 3, rows: 1 }),
}
