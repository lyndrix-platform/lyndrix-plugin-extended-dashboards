// The stage's living background: three soft light fields that drift slowly
// behind the cards. Their colours follow the house mode (the option of the
// view's `mode-select` card, or its helpers with the ids `day`, `evening`,
// `night`, `sleeping`), else the time of day. Only `transform` and `opacity`
// animate, on layers that are painted once; the cards above never repaint for it.
import React from 'react'
import { useDashboardContext } from '../context'
import { useEntity } from '../store'
import { useTicking } from '../ticker'
import { auraPhase } from './auraPhase'

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)

export const Aura = React.memo(function Aura() {
  const { api } = useDashboardContext()
  const card = api.cards('mode-select').find((c) => typeof c.entity === 'string')
  const select = card?.entity as string | undefined
  const helper = (id: string): string | undefined => {
    const mode = (Array.isArray(card?.modes) ? card.modes.filter(isRecord) : []).find((m) => m.id === id)
    return typeof mode?.entity === 'string' ? mode.entity : undefined
  }
  const current = useEntity(select)
  const day = useEntity(helper('day'))
  const evening = useEntity(helper('evening'))
  const night = useEntity(helper('night'))
  const sleeping = useEntity(helper('sleeping'))
  const hour = useTicking(() => new Date().getHours())
  const option = (Array.isArray(card?.options) ? card.options.filter(isRecord) : []).find((o) => String(o.value) === current?.s)
  const phase = auraPhase({
    optionIcon: typeof option?.icon === 'string' ? option.icon : undefined,
    on: { day: day?.s === 'on', evening: evening?.s === 'on', night: night?.s === 'on', sleeping: sleeping?.s === 'on' },
    hour,
  })
  return (
    <div className="ed-aura" data-phase={phase} aria-hidden="true">
      <i />
      <i />
      <i />
    </div>
  )
})
