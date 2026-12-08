import test from 'node:test'
import assert from 'node:assert/strict'
import {
  allLightsStatusKey, awayOpeningsOf, awayOutcome, awayWarnings, awayStepLabel, awayStepsOf, coverStatus, groupByRoom, guestsOf, playerLine, refsOf,
  steppedVolume, vacuumBattery,
} from '../app/ui/react/dash/cards/house/logic'
import type { CardConfig, EntityState } from '../app/ui/react/dash/types'

const st = (s: string, a: Record<string, unknown> = {}): EntityState => ({ s, a })
const room = (id: string, name: string, extra: Record<string, unknown>): CardConfig =>
  ({ type: 'room', id, name, readonly: false, confirm: false, ...extra })

test('refsOf keeps entries with an entity and drops the rest', () => {
  assert.deepEqual(refsOf([{ entity: 'd/cover.a', name: 'A' }, { name: 'no entity' }, null, 'x', { entity: '' }]), [
    { entity: 'd/cover.a', name: 'A', icon: undefined, mode: undefined },
  ])
  assert.deepEqual(refsOf(undefined), [])
})

test('covers and scenes group by room, each entity once, rooms without entries are left out', () => {
  const rooms = [
    room('a', 'Wohnzimmer', { covers: [{ entity: 'd/cover.one' }, { entity: 'd/cover.two' }], icon: 'weekend' }),
    room('b', 'Küche', {}),
    room('c', 'Bad', { covers: [{ entity: 'd/cover.two' }, { entity: 'd/cover.three' }], hidden: true }),
  ]
  const groups = groupByRoom(rooms, 'covers')
  assert.deepEqual(groups.map((g) => [g.name, g.icon, g.items.map((i) => i.entity)]), [
    ['Wohnzimmer', 'weekend', ['d/cover.one', 'd/cover.two']],
    ['Bad', 'meeting_room', ['d/cover.three']],
  ])
  assert.deepEqual(groupByRoom(rooms, 'scenes'), [])
})

test('scenes keep their mode', () => {
  const groups = groupByRoom([room('a', 'A', { scenes: [{ entity: 'd/scene.day', mode: 'Tag' }] })], 'scenes')
  assert.equal(groups[0].items[0].mode, 'Tag')
})

test('coverStatus: words for moving, open, closed and partly closed', () => {
  assert.deepEqual(coverStatus(undefined), { key: 'state.unavailable', closed: 0 })
  assert.deepEqual(coverStatus(st('unavailable')), { key: 'state.unavailable', closed: 0 })
  assert.deepEqual(coverStatus(st('opening', { current_position: 30 })), { key: 'cover.opening', closed: 70 })
  assert.deepEqual(coverStatus(st('closing')), { key: 'cover.closing', closed: 0 })
  assert.deepEqual(coverStatus(st('open', { current_position: 100 })), { key: 'cover.open', closed: 0 })
  assert.deepEqual(coverStatus(st('closed', { current_position: 0 })), { key: 'cover.closed', closed: 100 })
  assert.deepEqual(coverStatus(st('closed')), { key: 'cover.closed', closed: 100 })
  assert.deepEqual(coverStatus(st('open', { current_position: 50 })), { key: 'cover.closed_pct', params: { pct: 50 }, closed: 50 })
  // out-of-range positions are clamped
  assert.equal(coverStatus(st('open', { current_position: 140 })).closed, 0)
})

test('all-lights status', () => {
  assert.equal(allLightsStatusKey(undefined), 'state.unavailable')
  assert.equal(allLightsStatusKey(st('unknown')), 'state.unavailable')
  assert.equal(allLightsStatusKey(st('on')), 'tile.some_on')
  assert.equal(allLightsStatusKey(st('off')), 'tile.all_dark')
})

test('playerLine: track, app, then the state word', () => {
  assert.deepEqual(playerLine(undefined), { key: 'state.unavailable' })
  assert.deepEqual(playerLine(st('off')), { key: 'media.off' })
  assert.deepEqual(playerLine(st('standby')), { key: 'media.off' })
  assert.deepEqual(playerLine(st('playing', { media_artist: 'A', media_title: 'T' })), { text: 'A · T' })
  assert.deepEqual(playerLine(st('playing', { media_title: 'T' })), { text: 'T' })
  assert.deepEqual(playerLine(st('paused', { app_name: 'Radio' })), { text: 'Radio' })
  assert.deepEqual(playerLine(st('playing')), { key: 'media.playing' })
  assert.deepEqual(playerLine(st('idle')), { key: 'media.idle' })
})

test('steppedVolume stays between 0 and 1 and rounds to two decimals', () => {
  assert.equal(steppedVolume(0.3, 0.05), 0.35)
  assert.equal(steppedVolume(0.1 + 0.2, 0.05), 0.35)
  assert.equal(steppedVolume(0.98, 0.05), 1)
  assert.equal(steppedVolume(0.02, -0.05), 0)
})

test('vacuumBattery: a full robot in its dock shows no number', () => {
  assert.equal(vacuumBattery(st('docked', { battery_level: 100 })), null)
  assert.equal(vacuumBattery(st('docked', { battery_level: 80 })), 80)
  assert.equal(vacuumBattery(st('cleaning', { battery_level: 100 })), 100)
  assert.equal(vacuumBattery(st('cleaning')), null)
  assert.equal(vacuumBattery(undefined), null)
})

test('away: steps from the feature, outcome lists the failures', () => {
  const feature = { steps: [{ entity: 'd/light.all', action: 'turn_off', name: 'Alle Lichter aus' }, { entity: 'd/media_player.x', action: 'media_pause' }, { entity: 5 }] }
  const steps = awayStepsOf(feature)
  assert.equal(steps.length, 2)
  assert.equal(awayStepLabel(steps[0]), 'Alle Lichter aus')
  assert.equal(awayStepLabel(steps[1]), 'd/media_player.x · media_pause')
  assert.deepEqual(awayStepsOf(undefined), [])
  const ok = awayOutcome({ ok: true, steps: [{ entity: 'a', action: 'b', ok: true }] })
  assert.equal(ok.ok, true)
  const partly = awayOutcome({ ok: false, steps: [{ entity: 'a', action: 'b', ok: true }, { entity: 'c', action: 'd', ok: false }] })
  assert.equal(partly.ok, false)
  assert.deepEqual(partly.failed.map((s) => s.entity), ['c'])
  // an inconsistent answer (ok but a failed step) is not a success
  assert.equal(awayOutcome({ ok: true, steps: [{ entity: 'c', action: 'd', ok: false }] }).ok, false)
})

test('guestsOf picks the three fields', () => {
  assert.deepEqual(guestsOf({ wifi: 'd/image.w', text: 'hi', other: 1 }), { wifi: 'd/image.w', pairdrop: undefined, text: 'hi' })
  assert.equal(guestsOf(undefined), null)
})

test('awayOpeningsOf reads the server\'s 409 list: open stays open, anything else is unknown, junk is skipped', () => {
  assert.deepEqual(awayOpeningsOf([
    { entity: 'demo/binary_sensor.a', name: 'A', state: 'open' },
    { entity: 'demo/binary_sensor.b', state: 'unknown' },
    { entity: 'demo/binary_sensor.c', state: 'weird' },
    { name: 'no entity', state: 'open' },
    null,
  ]), [
    { entity: 'demo/binary_sensor.a', name: 'A', state: 'open' },
    { entity: 'demo/binary_sensor.b', name: undefined, state: 'unknown' },
    { entity: 'demo/binary_sensor.c', name: undefined, state: 'unknown' },
  ])
  assert.deepEqual(awayOpeningsOf(undefined), [])
})

test('awayWarnings: open and unknown are listed apart; no live link means "not checkable"; the server list wins', () => {
  const nameFor = (id: string) => id.split('.').pop()!
  const check = { open: ['x/binary_sensor.fenster'], unknown: ['x/binary_sensor.tuer'] }
  const base = { checking: true, live: true, check, server: null, nameFor }
  assert.deepEqual(awayWarnings(base), { open: ['fenster'], unknown: ['tuer'], unchecked: false })
  // link not open (connecting, retrying, unavailable): not checkable, last known open ones still named
  assert.deepEqual(awayWarnings({ ...base, live: false }), { open: ['fenster'], unknown: [], unchecked: true })
  assert.deepEqual(awayWarnings({ ...base, live: false, check: { open: [], unknown: ['x/binary_sensor.a'] } }), { open: [], unknown: [], unchecked: true })
  // switched off or nothing configured: silent, also without a link
  assert.deepEqual(awayWarnings({ ...base, checking: false, live: false }), { open: [], unknown: [], unchecked: false })
  // the server saw the states: its list is shown, with its own names
  const server = [{ entity: 'x/binary_sensor.k', name: 'Kueche', state: 'open' as const }, { entity: 'x/binary_sensor.b', state: 'unknown' as const }]
  assert.deepEqual(awayWarnings({ ...base, live: false, server }), { open: ['Kueche'], unknown: ['b'], unchecked: false })
})
