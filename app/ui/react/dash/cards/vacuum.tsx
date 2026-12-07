// `vacuum` — state of the robots with "start all" and "dock all".
import React from 'react'
import type { CardDefinition, CardProps } from '../contract'
import { isUnavailable, nameOf } from '../format'
import { call, canDo, Icon, useEntity, useLinkOpen } from '../hostApi'
import { useWords } from '../useWords'
import { refsOf, vacuumBattery, type Ref } from './house/logic'
import { CardHead } from './house/parts'
import schema, { attributesOf } from './schemas'

function VacuumRow({ vacuum }: { vacuum: Ref }) {
  const { t } = useWords()
  const state = useEntity(vacuum.entity)
  const battery = vacuumBattery(state)
  const text = isUnavailable(state)
    ? t('state.unavailable')
    : `${t(`vacuum.${state!.s}`, { defaultValue: state!.s })}${battery !== null ? ` · ${battery} %` : ''}`
  return (
    <div className="ed-vacuum__row ed-live">
      <b className="ed-clip">{vacuum.name ?? nameOf(vacuum.entity, state)}</b>
      <span className="ed-num">{text}</span>
    </div>
  )
}

function Vacuum({ config }: CardProps) {
  const { t } = useWords()
  const linkOpen = useLinkOpen()
  const vacuums = refsOf(config.vacuums)
  const available = (action: string) => linkOpen && vacuums.some((v) => canDo(v.entity, action))
  const run = (action: string) => vacuums.filter((v) => canDo(v.entity, action)).forEach((v) => void call(v.entity, action))
  return (
    <div className="ed-vacuum">
      <CardHead icon="vacuum" title={String(config.name ?? t('vacuum.title'))} />
      <div className="ed-vacuum__rows">{vacuums.map((vacuum) => <VacuumRow key={vacuum.entity} vacuum={vacuum} />)}</div>
      <div className="ed-vacuum__btns">
        <button type="button" className="ed-hbtn ed-hpress" disabled={!available('start')} aria-label={t('vacuum.start_all')} onClick={() => run('start')}>
          <Icon name="play_arrow" size={20} />
        </button>
        <button type="button" className="ed-hbtn ed-hpress" disabled={!available('return_to_base')} aria-label={t('vacuum.dock_all')} onClick={() => run('return_to_base')}>
          <Icon name="home" size={20} />
        </button>
      </div>
    </div>
  )
}

export const vacuum: CardDefinition = {
  component: Vacuum,
  schema: schema('vacuum'),
  attributes: attributesOf('vacuum'),
  ownTitle: true,
  size: () => ({ columns: 4, rows: 2 }),
}
