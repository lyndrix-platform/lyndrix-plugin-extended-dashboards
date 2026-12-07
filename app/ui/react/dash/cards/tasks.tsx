// `tasks` — the open items of up to four to-do lists, one list at a time.
// Display only: the schema marks the list entities as not controllable, so
// there is no way to tick an item off from here.
import React from 'react'
import type { CardDefinition, CardProps } from '../contract'
import { Icon } from '../icons'
import { query, useLink } from '../hostApi'
import { useWords } from '../useWords'
import { MAX_TASKS_SHOWN, toTasks } from './side/agenda'
import type { TaskItem } from './side/agenda'
import { failureOf, useRefreshed } from './side/refresh'
import schema from './schemas'

const TASKS_REFRESH_MS = 5 * 60 * 1000

interface ListConfig { id: string; label: string; entity: string }
interface ListResult { id: string; items: TaskItem[]; error: boolean; reason?: unknown }

async function loadLists(lists: ListConfig[]): Promise<ListResult[]> {
  const results = await Promise.all(lists.map(async (list): Promise<ListResult> => {
    try {
      return { id: list.id, items: toTasks(await query<unknown>('todo', { entity_id: list.entity })), error: false }
    } catch (err) {
      return { id: list.id, items: [], error: true, reason: err }
    }
  }))
  // Every list down is a failed refresh (the last good data stays, a retry follows soon); one list down shows as that list's note.
  if (results.length > 0 && results.every((r) => r.error)) throw failureOf(results.map((r) => r.reason), 'lists unavailable')
  return results
}

function Tasks({ config }: CardProps) {
  const { t, lang } = useWords()
  // The query is always sent. The first one can run before the view's stream has asked the connector
  // for the entities (`unknown_entity`): the retry ladder covers that, and a stream that opens re-runs it at once.
  const link = useLink().phase
  const lists = (Array.isArray(config.lists) ? config.lists : []) as ListConfig[]
  const [active, setActive] = React.useState(lists[0]?.id ?? '')
  const { data, failed } = useRefreshed(() => loadLists(lists), TASKS_REFRESH_MS, lists.length > 0, `${lists.map((l) => l.entity).join(',')}|${link === 'open'}`)
  const current = data?.find((list) => list.id === active) ?? data?.[0]
  const due = (item: TaskItem): string | null =>
    item.due ? new Intl.DateTimeFormat(lang, { weekday: 'short', day: 'numeric', month: 'numeric' }).format(item.due) : null
  let note: string | null = null
  if (!data) note = t(failed && link !== 'connecting' ? 'tasks.failed' : 'common.loading')
  else if (current?.error) note = t('tasks.failed')
  else if (!current || current.items.length === 0) note = t('tasks.empty')
  return (
    <div className="ed-tk">
      <h3 className="ed-card__title ed-tk__h"><Icon name="checklist" size={16} /><span className="ed-clip">{config.name || t('tasks.title')}</span></h3>
      {lists.length > 1 && (
        <div className="ed-tk__tabs" role="tablist">
          {lists.map((list) => {
            const count = data?.find((item) => item.id === list.id)?.items.length
            const selected = (current?.id ?? active) === list.id
            return (
              <button
                key={list.id} type="button" role="tab" aria-selected={selected}
                className={`ed-tap ed-tk__tab ed-num${selected ? ' ed-tk__tab--on' : ''}`}
                onClick={() => setActive(list.id)}
              >
                {list.label}{count ? ` ${count}` : ''}
              </button>
            )
          })}
        </div>
      )}
      <div className="ed-tk__list">
        {note && <div className="ed-sidequiet">{note}</div>}
        {!note && current!.items.slice(0, MAX_TASKS_SHOWN).map((item, index) => (
          <div className="ed-tk__item" key={`${item.summary}-${index}`}>
            <Icon name="circle" size={18} />
            <div className="ed-tk__txt">
              <span className="ed-clip">{item.summary}</span>
              {due(item) && <small className="ed-clip">{t('tasks.due', { date: due(item) })}</small>}
            </div>
          </div>
        ))}
        {!note && current!.items.length > MAX_TASKS_SHOWN && (
          <div className="ed-sidequiet">{t('tasks.more', { count: current!.items.length - MAX_TASKS_SHOWN })}</div>
        )}
      </div>
    </div>
  )
}

export const tasks: CardDefinition = { component: Tasks, schema: schema('tasks'), ownTitle: true, grow: 1, size: () => ({ columns: 4, rows: 4 }) }
