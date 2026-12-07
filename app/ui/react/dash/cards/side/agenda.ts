// Pure helpers of the calendar and tasks cards: what a `calendar` / `todo`
// query answers, turned into what the cards show. No React, testable in Node.
import { dayKey } from '../../../lib/format'

/** Longest window the host answers for a calendar query (days). */
export const MAX_QUERY_DAYS = 62
/** More events than fit; the list is cut at the card's bottom edge with a fade. */
export const MAX_EVENTS = 12
export const MAX_TASKS_SHOWN = 6

export interface AgendaEvent {
  summary: string
  start: Date
  allDay: boolean
}

export interface AgendaDay {
  key: string
  date: Date
  events: AgendaEvent[]
}

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)
const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/

/** A moment from epoch seconds, an ISO date-time or a bare date ("2026-12-08" is local midnight, not UTC). */
export function parseMoment(value: unknown): { date: Date; dateOnly: boolean } | null {
  let date: Date
  let dateOnly = false
  if (typeof value === 'number' && Number.isFinite(value)) {
    date = new Date(value * 1000)
  } else if (typeof value === 'string' && value) {
    dateOnly = DATE_ONLY.test(value.slice(0, 10)) && value.length === 10
    date = new Date(dateOnly ? `${value}T00:00:00` : value)
  } else {
    return null
  }
  return Number.isNaN(date.getTime()) ? null : { date, dateOnly }
}

/** Epoch-second window of a calendar query: now until `days` ahead, at most 62 days. */
export function queryWindow(nowMs: number, days: number): { from: number; to: number } {
  const span = Math.min(MAX_QUERY_DAYS, Math.max(1, Math.floor(days) || 1))
  const from = Math.floor(nowMs / 1000)
  return { from, to: from + span * 86400 }
}

/** Events of one `calendar` query result; anything without a readable start is dropped. */
export function toEvents(result: unknown): AgendaEvent[] {
  if (!Array.isArray(result)) return []
  const events: AgendaEvent[] = []
  for (const raw of result) {
    if (!isRecord(raw)) continue
    const start = parseMoment(raw.start)
    if (!start) continue
    const summary = [raw.summary, raw.message, raw.title].find((v): v is string => typeof v === 'string' && v.trim() !== '')
    events.push({
      summary: (summary ?? '').trim().slice(0, 120),
      start: start.date,
      allDay: typeof raw.all_day === 'boolean' ? raw.all_day : start.dateOnly,
    })
  }
  return events
}

/** Several calendars as one list: the same appointment in two calendars shows once, in start order. */
export function mergeEvents(lists: readonly AgendaEvent[][]): AgendaEvent[] {
  const unique = new Map<string, AgendaEvent>()
  for (const event of lists.flat()) unique.set(`${event.start.getTime()}|${event.allDay ? 1 : 0}|${event.summary}`, event)
  return [...unique.values()].sort((a, b) => a.start.getTime() - b.start.getTime())
}

/** The next days, grouped; all-day entries lead their day. */
export function groupByDay(events: readonly AgendaEvent[], limit = MAX_EVENTS): AgendaDay[] {
  const days: AgendaDay[] = []
  for (const event of events.slice(0, limit)) {
    const key = dayKey(event.start)
    let day = days[days.length - 1]
    if (!day || day.key !== key) {
      day = { key, date: new Date(event.start.getFullYear(), event.start.getMonth(), event.start.getDate()), events: [] }
      days.push(day)
    }
    if (event.allDay) day.events.splice(day.events.filter((item) => item.allDay).length, 0, event)
    else day.events.push(event)
  }
  return days
}

export interface TaskItem {
  summary: string
  due: Date | null
  /** the due value had no time of day */
  dueDateOnly: boolean
}

/** Open items of one `todo` query result (completed ones are dropped). */
export function toTasks(result: unknown): TaskItem[] {
  if (!Array.isArray(result)) return []
  const items: TaskItem[] = []
  for (const raw of result) {
    if (!isRecord(raw)) continue
    if (typeof raw.status === 'string' && raw.status !== 'needs_action') continue
    const summary = typeof raw.summary === 'string' ? raw.summary.trim().slice(0, 120) : ''
    if (!summary) continue
    const due = parseMoment(raw.due)
    items.push({ summary, due: due?.date ?? null, dueDateOnly: due?.dateOnly ?? false })
  }
  return items
}
