import test from 'node:test'
import assert from 'node:assert/strict'
import { groupByDay, mergeEvents, parseMoment, queryWindow, toEvents, toTasks } from '../app/ui/react/dash/cards/side/agenda'
import { MAX_CUSTOM_MINUTES, durationText, stepMinutes } from '../app/ui/react/dash/cards/side/timerMath'
import { downCount, pipelineNote, resultAt, temperatureTone } from '../app/ui/react/dash/cards/side/status'

test('a bare date is local midnight, an epoch is seconds', () => {
  const day = parseMoment('2026-12-08')!
  assert.equal(day.dateOnly, true)
  assert.deepEqual([day.date.getFullYear(), day.date.getMonth(), day.date.getDate(), day.date.getHours()], [2026, 11, 8, 0])
  const epoch = parseMoment(1_790_000_000)!
  assert.equal(epoch.date.getTime(), 1_790_000_000_000)
  assert.equal(parseMoment('not a date'), null)
  assert.equal(parseMoment(undefined), null)
})

test('the query window is in epoch seconds and never longer than 62 days', () => {
  assert.deepEqual(queryWindow(1_000_500, 7), { from: 1000, to: 1000 + 7 * 86400 })
  assert.equal(queryWindow(0, 500).to, 62 * 86400)
  assert.equal(queryWindow(0, 0).to, 86400)
})

test('events: epoch, ISO and date-only starts; unreadable ones are dropped', () => {
  const events = toEvents([
    { summary: 'Arzt', start: 1_790_000_000, end: 1_790_003_600, all_day: false },
    { summary: 'Geburtstag', start: '2026-12-08', all_day: true },
    { message: 'Nur message', start: '2026-12-09T10:30:00' },
    { summary: 'kaputt', start: 'gestern' },
    'kein objekt',
  ])
  assert.deepEqual(events.map((e) => [e.summary, e.allDay]), [['Arzt', false], ['Geburtstag', true], ['Nur message', false]])
  assert.deepEqual(toEvents(null), [])
  assert.deepEqual(toEvents({ events: [] }), [])
})

test('merging: the same appointment in two calendars shows once, in start order', () => {
  const a = toEvents([{ summary: 'Essen', start: 2000 }, { summary: 'Sport', start: 1000 }])
  const b = toEvents([{ summary: 'Essen', start: 2000 }])
  assert.deepEqual(mergeEvents([a, b]).map((e) => e.summary), ['Sport', 'Essen'])
})

test('grouping by day: all-day entries lead, days change at local midnight', () => {
  const events = toEvents([
    { summary: 'Mittag', start: '2026-12-08T12:00:00' },
    { summary: 'Feiertag', start: '2026-12-08', all_day: true },
    { summary: 'Früh', start: '2026-12-08T07:00:00' },
    { summary: 'Morgen', start: '2026-12-09T09:00:00' },
  ])
  const days = groupByDay(mergeEvents([events]))
  assert.equal(days.length, 2)
  assert.deepEqual(days[0].events.map((e) => e.summary), ['Feiertag', 'Früh', 'Mittag'])
  assert.deepEqual(days[1].events.map((e) => e.summary), ['Morgen'])
})

test('grouping cuts at the limit', () => {
  const many = toEvents(Array.from({ length: 30 }, (_, i) => ({ summary: `E${i}`, start: 1_790_000_000 + i * 3600 })))
  assert.equal(groupByDay(many, 12).reduce((sum, d) => sum + d.events.length, 0), 12)
})

test('tasks: open items only, with an optional due date', () => {
  const items = toTasks([
    { summary: 'Milch', uid: 'a', status: 'needs_action', due: '2026-12-10' },
    { summary: 'Erledigt', uid: 'b', status: 'completed' },
    { summary: 'Ohne Status' },
    { summary: '  ', status: 'needs_action' },
  ])
  assert.deepEqual(items.map((i) => i.summary), ['Milch', 'Ohne Status'])
  assert.equal(items[0].dueDateOnly, true)
  assert.equal(items[0].due!.getDate(), 10)
  assert.equal(items[1].due, null)
  assert.deepEqual(toTasks('x'), [])
})

test('custom timer steps are fine at first and coarser later, within bounds', () => {
  assert.equal(stepMinutes(20, true), 25)
  assert.equal(stepMinutes(5, true), 6)
  assert.equal(stepMinutes(10, false), 9)
  assert.equal(stepMinutes(1, false), 1)
  assert.equal(stepMinutes(MAX_CUSTOM_MINUTES, true), MAX_CUSTOM_MINUTES)
  assert.equal(stepMinutes(60, true), 75)
})

test('durations read as minutes, hours or both', () => {
  const t = (key: string, o: Record<string, unknown> = {}) => `${key}:${Object.values(o).join(',')}`
  assert.equal(durationText(20, t), 'timers.preset:20')
  assert.equal(durationText(120, t), 'timers.hours:2')
  assert.equal(durationText(90, t), 'timers.hours_minutes:1,30')
})

test('checks: failed ones are counted, results match by position then by name', () => {
  const nodes = [{ name: 'A', ok: true, ms: 1, detail: null }, { name: 'B', ok: false, ms: 2, detail: 'HTTP 502' }]
  assert.equal(downCount({ nodes, apps: [{ name: 'C', ok: false, ms: 3, detail: null }] }), 2)
  assert.equal(downCount(null), 0)
  assert.equal(resultAt(nodes, 1, 'B')!.detail, 'HTTP 502')
  assert.equal(resultAt(nodes, 0, 'B')!.name, 'B')
  assert.equal(resultAt(nodes, 5, 'Z'), undefined)
  assert.equal(resultAt(undefined, 0, 'A'), undefined)
})

test('temperature tones and pipeline notes', () => {
  assert.deepEqual([40, 65, 80].map(temperatureTone), ['ok', 'warm', 'hot'])
  assert.equal(pipelineNote({ configured: false, tasks: [] }), 'setup')
  assert.equal(pipelineNote({ configured: true, tasks: [], errors: ['x'] }), 'failed')
  assert.equal(pipelineNote({ configured: true, tasks: [] }), 'empty')
  assert.equal(pipelineNote({ configured: true, tasks: [{ title: 't', status: 'work' }] }), null)
})

test('a broken entity id (bad_entity) is not retried; everything else keeps the ladder', async () => {
  const { DashApiError } = await import('../app/ui/react/dash/api')
  const { failureOf, isPermanent, retryDelay } = await import('../app/ui/react/dash/cards/side/refresh')
  const bad = new DashApiError(400, 'bad_entity', 'x')
  const down = new DashApiError(503, 'not_connected', 'x')
  assert.equal(isPermanent(bad), true)
  assert.equal(isPermanent(down), false)
  assert.equal(retryDelay(1, 600_000, isPermanent(bad)), null)
  assert.equal(retryDelay(1, 600_000, false), 3_000)
  assert.equal(retryDelay(9, 600_000, false), 60_000)
  assert.equal(retryDelay(0, 600_000, false), 600_000)
  assert.equal(isPermanent(failureOf([bad, bad], 'm')), true)
  assert.equal(isPermanent(failureOf([bad, down], 'm')), false)
})

test('scroll edges: which side of a list hides more', async () => {
  const { edgesOf } = await import('../app/ui/react/dash/cards/side/scrollEdges')
  assert.equal(edgesOf(0, 85, 85), 'none')
  assert.equal(edgesOf(0, 85, 198), 'below')
  assert.equal(edgesOf(40, 85, 198), 'both')
  assert.equal(edgesOf(113, 85, 198), 'above')
  assert.equal(edgesOf(0, 85, 86), 'none')
})
