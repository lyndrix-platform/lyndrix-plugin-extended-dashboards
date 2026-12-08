// `calendar` — the next days of up to six calendars, grouped by day, with an
// optional "next waste collection" row. Events come from `query('calendar')`
// per calendar entity; refreshed every ten minutes and when the tab returns.
import React from 'react'
import type { CardDefinition, CardProps } from '../contract'
import { clockTime, dayHeading, dayKey } from '../../lib/format'
import { isUnavailable } from '../format'
import { Icon } from '../icons'
import { query, useEntity, useLink } from '../hostApi'
import { useTicking } from '../ticker'
import { useWords } from '../useWords'
import { groupByDay, mergeEvents, queryWindow, toEvents } from './side/agenda'
import type { AgendaEvent } from './side/agenda'
import { failureOf, useRefreshed } from './side/refresh'
import schema, { attributesOf } from './schemas'

const CALENDAR_REFRESH_MS = 10 * 60 * 1000

async function loadEvents(entities: string[], days: number): Promise<AgendaEvent[]> {
  const { from, to } = queryWindow(Date.now(), days)
  const answers = await Promise.allSettled(entities.map((entity_id) => query<unknown>('calendar', { entity_id, from, to })))
  const ok = answers.filter((a): a is PromiseFulfilledResult<unknown> => a.status === 'fulfilled')
  // One calendar down is not a failure; all of them down is.
  if (ok.length === 0 && answers.length > 0) throw failureOf(answers.flatMap((a) => (a.status === 'rejected' ? [a.reason] : [])), 'calendar unavailable')
  return mergeEvents(ok.map((a) => toEvents(a.value)))
}

function WasteRow({ entity }: { entity: string }) {
  const { t } = useWords()
  const state = useEntity(entity)
  if (isUnavailable(state) || !state!.s) return null
  return (
    <div className="ed-cal__waste">
      <Icon name="delete" size={16} />
      <b>{t('calendar.waste')}</b>
      <span className="ed-clip">{state!.s}</span>
    </div>
  )
}

function Calendar({ config }: CardProps) {
  const { t, lang } = useWords()
  // The query is always sent. The first one can run before the view's stream has asked the connector
  // for the entities (`unknown_entity`): the retry ladder covers that, and a stream that opens re-runs it at once.
  const link = useLink().phase
  const entities = (Array.isArray(config.entities) ? config.entities : []) as string[]
  const days = typeof config.days === 'number' ? config.days : 7
  const waste = typeof config.waste === 'string' && config.waste ? config.waste : null
  const { data, failed } = useRefreshed(() => loadEvents(entities, days), CALENDAR_REFRESH_MS, entities.length > 0, `${entities.join(',')}|${days}|${link === 'open'}`)
  // "Today"/"tomorrow" move at midnight without a new fetch.
  const today = useTicking(() => dayKey(new Date()))
  const groups = React.useMemo(() => groupByDay(data ?? []), [data, today])
  const labels = { today: t('calendar.today'), tomorrow: t('calendar.tomorrow') }
  return (
    <div className="ed-cal">
      <h3 className="ed-card__title ed-cal__h"><Icon name="calendar_month" size={16} /><span className="ed-clip">{config.name || t('calendar.title')}</span></h3>
      <div className="ed-cal__list">
        {groups.map((day) => (
          <section key={day.key} className="ed-cal__day">
            <h4 className="ed-clip">{dayHeading(day.date, lang, labels)}</h4>
            {day.events.map((event, index) => (
              <div className={`ed-cal__ev${event.allDay ? ' ed-cal__ev--allday' : ''}`} key={`${event.start.getTime()}-${index}`}>
                <b className="ed-num">{event.allDay ? t('calendar.all_day') : clockTime(event.start, lang)}</b>
                <span className="ed-clip">{event.summary}</span>
              </div>
            ))}
          </section>
        ))}
        {groups.length === 0 && (
          <div className="ed-sidequiet">
            {entities.length === 0 ? t('calendar.empty', { days }) : t(data ? 'calendar.empty' : failed && link !== 'connecting' ? 'calendar.failed' : 'common.loading', { days })}
          </div>
        )}
      </div>
      {waste && <WasteRow entity={waste} />}
    </div>
  )
}

export const calendar: CardDefinition = {
  component: Calendar,
  schema: schema('calendar'),
  attributes: attributesOf('calendar'),
  ownTitle: true,
  grow: 1.25,
  size: () => ({ columns: 4, rows: 5 }),
}
