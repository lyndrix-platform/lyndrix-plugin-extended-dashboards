// `energy` — current power, price and the month's consumption and cost.
import React from 'react'
import type { CardDefinition, CardProps } from '../contract'
import { isUnavailable } from '../format'
import { useEntity } from '../hostApi'
import { num } from '../../lib/format'
import { useWords } from '../useWords'
import { CardHead } from './house/parts'
import schema from './schemas'

const optional = (value: unknown): string | undefined => (typeof value === 'string' && value ? value : undefined)

function Energy({ config }: CardProps) {
  const { t, lang } = useWords()
  const priceId = optional(config.price)
  const power = useEntity(optional(config.power))
  const price = useEntity(priceId)
  const energy = useEntity(optional(config.month_energy))
  const cost = useEntity(optional(config.month_cost))
  const unit = (state: typeof power, fallback: string) =>
    typeof state?.a.unit_of_measurement === 'string' && state.a.unit_of_measurement ? state.a.unit_of_measurement : fallback
  const value = (state: typeof power, digits: number) => (isUnavailable(state) ? null : num(state!.s, lang, digits))
  const watts = value(power, 0)
  const cents = value(price, 1)
  const month = [
    value(energy, 0) !== null ? `${value(energy, 0)} ${unit(energy, 'kWh')}` : null,
    value(cost, 2) !== null ? `${value(cost, 2)} ${unit(cost, '€')}` : null,
  ].filter(Boolean)
  return (
    <div className="ed-energy">
      <CardHead icon="bolt" title={String(config.name ?? t('energy.title'))} />
      <div className="ed-energy__big ed-num ed-live">
        {watts ?? '–'} <small>{unit(power, 'W')}</small>
      </div>
      {priceId && (
        <div className="ed-energy__sub ed-clip ed-num ed-live">{t('energy.price', { value: cents ?? '–', unit: unit(price, 'ct/kWh') })}</div>
      )}
      {month.length > 0 && <div className="ed-energy__sub ed-clip ed-num ed-live">{t('energy.month', { value: month.join(' · ') })}</div>}
    </div>
  )
}

export const energy: CardDefinition = {
  component: Energy,
  schema: schema('energy'),
  ownTitle: true,
  size: () => ({ columns: 4, rows: 2 }),
}
