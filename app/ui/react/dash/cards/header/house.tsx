// The "house" sheet: who is where, the alarm system, the smoke detectors, open
// windows and doors. Opened by the `people` card and by the open-window chip of
// the `notices` card.
import React from 'react'
import type { CardConfig } from '../../types'
import { useDashboardContext } from '../../context'
import { isUnavailable, nameOf } from '../../format'
import { openSheet } from '../../hostApi'
import { Icon } from '../../icons'
import { useEntities, useEntity } from '../../store'
import { Section, Sheet } from '../../ui/Sheet'
import { useWords } from '../../useWords'
import { detectorLevel, openingState, partlyUnreadable, problemActive, useOpenings, useSafety } from '../../features/safety'
import type { SmokeDetector } from '../../features/safety'
import { Lines, useSince } from './rows'
import type { RowTone } from './rows'

export interface Person { label: string; name?: string; entity: string }

/** The persons of every `people` card of the view, once each. */
export function personsOf(cards: readonly CardConfig[]): Person[] {
  const seen = new Set<string>()
  const out: Person[] = []
  for (const card of cards) {
    for (const p of Array.isArray(card.persons) ? card.persons : []) {
      if (typeof p !== 'object' || p === null) continue
      const { label, name, entity } = p as Record<string, unknown>
      if (typeof entity !== 'string' || seen.has(entity)) continue
      seen.add(entity)
      out.push({ label: String(label ?? ''), name: typeof name === 'string' ? name : undefined, entity })
    }
  }
  return out
}

export const openHouse = (): void => openSheet(() => <HouseSheet />)

function PersonRow({ person }: { person: Person }) {
  const { t } = useWords()
  const state = useEntity(person.entity)
  const since = useSince(state?.lc)
  const home = state?.s === 'home'
  const where = isUnavailable(state) ? t('house.unknown_place') : home ? t('house.home') : state!.s === 'not_home' ? t('house.away') : state!.s
  return (
    <div className={`ed-hdr-row${home ? '' : ' ed-hdr-row--away'}`}>
      <span className={`ed-people__av ed-people__av--sm${home ? '' : ' ed-people__av--away'}`} aria-hidden="true">{person.label}</span>
      <Lines title={person.name ?? person.label} value={where} />
      {since && <small className="ed-num">{since}</small>}
    </div>
  )
}

export const alarmTone = (value: string): RowTone => (value === 'triggered' ? 'down' : value === 'pending' || value === 'arming' ? 'warn' : value.startsWith('armed') ? 'ok' : '')

function AlarmRow({ entity }: { entity: string }) {
  const { t } = useWords()
  const state = useEntity(entity)
  const since = useSince(state?.lc)
  const value = state?.s ?? 'unknown'
  const tone = alarmTone(value)
  return (
    <div className={`ed-hdr-row${tone ? ` ed-hdr-row--${tone}` : ''}`}>
      <Icon name={value === 'triggered' ? 'gpp_maybe' : value.startsWith('armed') ? 'verified_user' : 'shield'} size={22} />
      <Lines title={t(`alarm.${value}`, { defaultValue: t('alarm.unknown') })} />
      {since && <small className="ed-num">{since}</small>}
    </div>
  )
}

/** Battery, fault, end of life … from the sensor id; falls back to a generic word. */
function problemLabel(entityId: string, t: (key: string) => string): string {
  for (const kind of ['battery', 'end_of_life', 'fault', 'self_test', 'online', 'tamper']) {
    if (entityId.includes(kind)) return t(`smoke.problem.${kind}`)
  }
  return t('smoke.problem.other')
}

function SmokeRow({ detector, rooms }: { detector: SmokeDetector; rooms: readonly CardConfig[] }) {
  const { t } = useWords()
  const ids = [detector.entity, ...detector.problems]
  const level = useEntities(ids, (get) => detectorLevel(detector, get))
  // Which problem sensors report trouble.
  const problems = useEntities(ids, (get) => detector.problems.filter((id) => problemActive(get(id))).map((id) => problemLabel(id, t)).join(' · '))
  const unreadable = useEntities(ids, (get) => partlyUnreadable(detector, get))
  const main = useEntity(detector.entity)
  const room = detector.room ? rooms.find((card) => card.id === detector.room)?.name : undefined
  const text = level === 'fire' ? t('smoke.fire') : isUnavailable(main) ? t('smoke.offline') : problems || t(unreadable ? 'smoke.partly_unknown' : 'smoke.ok')
  return (
    <div className={`ed-hdr-row ed-hdr-row--${level === 'fire' ? 'down' : level === 'problem' ? 'warn' : 'ok'}`}>
      <Icon name={level === 'ok' ? 'check_circle' : level === 'fire' ? 'local_fire_department' : 'warning'} size={22} />
      <Lines title={detector.name ?? room ?? nameOf(detector.entity, main)} value={text} />
      {room && detector.name && <small>{room}</small>}
    </div>
  )
}

function OpeningRow({ entity, name }: { entity: string; name?: string }) {
  const { t } = useWords()
  const state = useEntity(entity)
  const since = useSince(state?.lc)
  const kind = openingState(state)
  const open = kind === 'open'
  // An unknown state (unavailable, unknown, not delivered) is not "closed": same warning tone as an open one.
  return (
    <div className={`ed-hdr-row${kind === 'closed' ? '' : ' ed-hdr-row--warn'}`}>
      <Icon name={open ? 'door_open' : 'door_front'} size={22} />
      <Lines title={name ?? nameOf(entity, state)} value={kind === 'unknown' ? t('state.unavailable') : t(open ? 'sensor.open' : 'sensor.closed')} />
      {open && since && <small className="ed-num">{since}</small>}
    </div>
  )
}

export function HouseSheet() {
  const { t } = useWords()
  const { api } = useDashboardContext()
  const safety = useSafety(api.features)
  const open = useOpenings(api.features)
  const persons = personsOf(api.cards('people'))
  const rooms = api.cards('room')
  const alarm = safety?.alarm
  const smoke = safety?.smoke ?? []
  // Open ones first, then the rest in configured order.
  const openings = [...(safety?.openings ?? [])].sort((a, b) => Number(open.includes(b.entity)) - Number(open.includes(a.entity)))
  return (
    <Sheet title={t('house.title')} icon="home">
      <div className="ed-house__cols">
        {(persons.length > 0 || alarm) && (
          <Section title={t('house.people')} icon="groups">
            {persons.map((person) => <PersonRow key={person.entity} person={person} />)}
            {alarm && <AlarmRow entity={alarm} />}
          </Section>
        )}
        {smoke.length > 0 && (
          <Section title={t('smoke.title')} icon="local_fire_department">
            {smoke.map((detector) => <SmokeRow key={detector.entity} detector={detector} rooms={rooms} />)}
          </Section>
        )}
        {openings.length > 0 && (
          <Section title={t('house.openings')} icon="window">
            {openings.map((item) => <OpeningRow key={item.entity} entity={item.entity} name={item.name} />)}
          </Section>
        )}
      </div>
    </Sheet>
  )
}
