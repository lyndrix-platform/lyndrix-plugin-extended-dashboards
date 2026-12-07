// Thermostat row: current temperature, target with minus and plus.
import React from 'react'
import { Icon } from '../../icons'
import { isUnavailable } from '../../format'
import { call, canDo, useBusy, useEntity, useLinkOpen } from '../../hostApi'
import { num } from '../../../lib/format'
import { useWords } from '../../useWords'
import { targetStep } from './devices'

export function ClimateRow({ entity, readonly }: { entity: string; readonly: boolean }) {
  const { t, lang } = useWords()
  const state = useEntity(entity)
  const busy = useBusy(entity)
  const linkOpen = useLinkOpen()
  const dead = isUnavailable(state)
  const a = state?.a ?? {}
  const target = typeof a.temperature === 'number' ? a.temperature : null
  const current = typeof a.current_temperature === 'number' ? a.current_temperature : null
  const step = typeof a.target_temp_step === 'number' && a.target_temp_step > 0 ? a.target_temp_step : 0.5
  const min = typeof a.min_temp === 'number' ? a.min_temp : 5
  const max = typeof a.max_temp === 'number' ? a.max_temp : 30
  const heating = a.hvac_action === 'heating'
  const set = (delta: number) => {
    if (target !== null) void call(entity, 'set_temperature', { temperature: targetStep(target, delta, step, min, max) })
  }
  // Kept: the step is computed from the shown target, which may be stale with the stream down (and no new target arrives to step from).
  const can = !readonly && linkOpen && !dead && target !== null && canDo(entity, 'set_temperature')
  return (
    <div className={`ed-roomrow ed-roomclim ed-live${heating ? ' is-heat' : ''}${busy ? ' ed-busy' : ''}`}>
      <div className="ed-roomrow__art"><Icon name="thermostat" size={24} /></div>
      <div className="ed-roomrow__txt ed-clip">
        <b>{t('climate.title')}</b>
        <span className="ed-roomrow__sub ed-clip ed-num">
          {dead ? t('state.unavailable') : t(heating ? 'climate.heating' : 'climate.now', { value: num(current, lang, 1) ?? '–' })}
        </span>
      </div>
      <button type="button" className="ed-roombtn" aria-label={t('climate.lower')} disabled={!can} onClick={() => set(-step)}>
        <Icon name="remove" size={20} />
      </button>
      <b className="ed-roomclim__t ed-num">{target === null ? '–' : `${num(target, lang, step < 1 ? 1 : 0)}°`}</b>
      <button type="button" className="ed-roombtn" aria-label={t('climate.raise')} disabled={!can} onClick={() => set(step)}>
        <Icon name="add" size={20} />
      </button>
    </div>
  )
}
