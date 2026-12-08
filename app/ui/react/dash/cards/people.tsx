// `people` — who is home, one avatar each; one tap opens the house sheet. With
// the `safety` feature the old header's shield sits beside it (alarm system and
// smoke detectors in one icon).
import React from 'react'
import type { CardDefinition, CardProps } from '../contract'
import { Icon } from '../icons'
import { useEntities, useEntity } from '../store'
import { useWords } from '../useWords'
import { useSafety, useSmokeLevel } from '../features/safety'
import { alarmTone, openHouse, personsOf } from './header/house'
import type { Person } from './header/house'
import schema from './schemas'

function Avatar({ person }: { person: Person }) {
  const state = useEntity(person.entity)
  const home = state?.s === 'home'
  return <span className={`ed-people__av ed-live${home ? '' : ' ed-people__av--away'}`} aria-hidden="true">{person.label}</span>
}

/** Alarm system and smoke detectors in one shield. Fire outranks everything. */
function Shield({ features }: { features: Record<string, unknown> }) {
  const { t } = useWords()
  const safety = useSafety(features)
  const alarm = useEntity(safety?.alarm)
  const smoke = useSmokeLevel(features)
  if (!safety || (!safety.alarm && !safety.smoke.length && !safety.openings.length)) return null
  const value = safety.alarm ? alarm?.s ?? 'unknown' : null
  const armed = !!value && value.startsWith('armed')
  let tone = value ? alarmTone(value) : ''
  let icon = armed ? 'verified_user' : 'shield'
  if (smoke === 'fire' || value === 'triggered') {
    tone = 'down'
    icon = smoke === 'fire' ? 'local_fire_department' : 'gpp_maybe'
  } else if (smoke === 'problem' && tone !== 'down') tone = 'warn'
  const parts = [value ? t(`alarm.${value}`, { defaultValue: t('alarm.unknown') }) : null, smoke !== 'none' ? t(`smoke.summary.${smoke}`) : null].filter(Boolean)
  return (
    <button
      type="button"
      className={`ed-people__shield ed-live${tone ? ` ed-people__shield--${tone}` : ''}`}
      aria-label={`${parts.join(', ')}. ${t('house.open')}`}
      onClick={openHouse}
    >
      <Icon name={icon} size={24} />
    </button>
  )
}

function People({ config, dashboard }: CardProps) {
  const { t } = useWords()
  const persons = personsOf([config])
  const ids = persons.map((p) => p.entity)
  const home = useEntities(ids, (get) => ids.filter((id) => get(id)?.s === 'home').length)
  return (
    <div className="ed-people">
      {persons.length > 0 && (
        <button type="button" className="ed-people__who" aria-label={t('header.people', { home, count: persons.length })} onClick={openHouse}>
          {persons.map((person) => <Avatar key={person.entity} person={person} />)}
        </button>
      )}
      <Shield features={dashboard.features} />
    </div>
  )
}

export const people: CardDefinition = { component: People, schema: schema('people'), chrome: false, size: () => ({ columns: 3, rows: 1 }) }
