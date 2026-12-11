import test from 'node:test'
import assert from 'node:assert/strict'
import { checkOpenings, detectorLevel, detectorRow, openingState, firingIds, firingKey, openIds, problemActive, readSafety, smokeLevel, worstLevel } from '../app/ui/react/dash/features/safety/logic'
import type { SmokeDetector } from '../app/ui/react/dash/features/safety/logic'
import type { EntityState } from '../app/ui/react/dash/types'

const s = (state: string, a: Record<string, unknown> = {}, lc?: number): EntityState => ({ s: state, a, lc })
const world = (states: Record<string, EntityState>) => (id: string) => states[id]
const detector: SmokeDetector = { entity: 'demo/binary_sensor.smoke', problems: ['demo/binary_sensor.fault', 'demo/binary_sensor.online'] }

test('a problem sensor is on when something is wrong, a connectivity sensor when it is off', () => {
  assert.equal(problemActive(s('on')), true)
  assert.equal(problemActive(s('off')), false)
  assert.equal(problemActive(s('off', { device_class: 'connectivity' })), true)
  assert.equal(problemActive(s('on', { device_class: 'connectivity' })), false)
})

test('a sensor nobody reports is no problem of its own', () => {
  assert.equal(problemActive(undefined), false)
  assert.equal(problemActive(s('unavailable')), false)
  assert.equal(problemActive(s('unknown', { device_class: 'connectivity' })), false)
})

test('detectorLevel: smoke outranks a problem, a problem outranks ok', () => {
  const quiet = { 'demo/binary_sensor.smoke': s('off'), 'demo/binary_sensor.fault': s('off'), 'demo/binary_sensor.online': s('on', { device_class: 'connectivity' }) }
  assert.equal(detectorLevel(detector, world(quiet)), 'ok')
  assert.equal(detectorLevel(detector, world({ ...quiet, 'demo/binary_sensor.fault': s('on') })), 'problem')
  assert.equal(detectorLevel(detector, world({ ...quiet, 'demo/binary_sensor.online': s('off', { device_class: 'connectivity' }) })), 'problem')
  assert.equal(detectorLevel(detector, world({ ...quiet, 'demo/binary_sensor.smoke': s('on'), 'demo/binary_sensor.fault': s('on') })), 'fire')
})

test('detectorLevel: a detector that cannot be reached is a problem', () => {
  assert.equal(detectorLevel(detector, world({})), 'problem')
  assert.equal(detectorLevel(detector, world({ 'demo/binary_sensor.smoke': s('unavailable') })), 'problem')
})

test('worstLevel: fire, then problem, then ok, none without detectors', () => {
  assert.equal(worstLevel([]), 'none')
  assert.equal(worstLevel(['ok', 'ok']), 'ok')
  assert.equal(worstLevel(['ok', 'problem', 'ok']), 'problem')
  assert.equal(worstLevel(['problem', 'fire', 'ok']), 'fire')
  assert.equal(worstLevel(['none', 'ok']), 'ok')
})

test('smokeLevel takes the worst over all detectors', () => {
  const other: SmokeDetector = { entity: 'demo/binary_sensor.hall', problems: [] }
  const get = world({ 'demo/binary_sensor.smoke': s('off'), 'demo/binary_sensor.fault': s('off'), 'demo/binary_sensor.online': s('on', { device_class: 'connectivity' }), 'demo/binary_sensor.hall': s('on') })
  assert.equal(smokeLevel([detector, other], get), 'fire')
  assert.equal(smokeLevel([], get), 'none')
})

test('the firing key changes when a detector goes off again', () => {
  const list = [detector, { entity: 'demo/binary_sensor.hall', problems: [] }]
  assert.equal(firingKey(list, world({ 'demo/binary_sensor.smoke': s('off') })), '')
  const first = firingKey(list, world({ 'demo/binary_sensor.smoke': s('on', {}, 100) }))
  const again = firingKey(list, world({ 'demo/binary_sensor.smoke': s('on', {}, 200) }))
  assert.equal(first, 'demo/binary_sensor.smoke@100')
  assert.notEqual(first, again)
  assert.equal(firingKey(list, world({ 'demo/binary_sensor.smoke': s('on', {}, 1), 'demo/binary_sensor.hall': s('on', {}, 2) })), 'demo/binary_sensor.smoke@1|demo/binary_sensor.hall@2')
  assert.deepEqual(firingIds('demo/binary_sensor.smoke@1|demo/binary_sensor.hall@2'), ['demo/binary_sensor.smoke', 'demo/binary_sensor.hall'])
  assert.deepEqual(firingIds(''), [])
})

test('openIds lists the open windows and doors in configured order', () => {
  const openings = [{ entity: 'demo/binary_sensor.a' }, { entity: 'demo/binary_sensor.b' }, { entity: 'demo/binary_sensor.c' }]
  assert.deepEqual(openIds(openings, world({ 'demo/binary_sensor.a': s('off'), 'demo/binary_sensor.b': s('on'), 'demo/binary_sensor.c': s('on') })), ['demo/binary_sensor.b', 'demo/binary_sensor.c'])
  assert.deepEqual(openIds(openings, world({})), [])
})

test('readSafety fills in what is missing and is null without a block', () => {
  assert.equal(readSafety({}), null)
  assert.deepEqual(readSafety({ safety: {} }), { alarm: undefined, smoke: [], openings: [] })
  const read = readSafety({ safety: { alarm: 'demo/alarm_control_panel.x', smoke: [{ entity: 'demo/binary_sensor.s', room: 'hall' }, { name: 'no entity' }] } })
  assert.equal(read?.smoke.length, 1)
  assert.deepEqual(read?.smoke[0].problems, [])
  assert.equal(read?.smoke[0].room, 'hall')
})

test('openingState: only on is open, only off is closed; unavailable, unknown, odd values and a missing entity are unknown', () => {
  assert.equal(openingState(s('on')), 'open')
  assert.equal(openingState(s('off')), 'closed')
  assert.equal(openingState(s('unavailable')), 'unknown')
  assert.equal(openingState(s('unknown')), 'unknown')
  assert.equal(openingState(s('')), 'unknown')
  assert.equal(openingState(undefined), 'unknown')
})

test('checkOpenings sorts open and unknown ones apart, in configured order; closed ones are in neither list', () => {
  const openings = ['a', 'b', 'c', 'd', 'e'].map((x) => ({ entity: `demo/binary_sensor.${x}` }))
  const check = checkOpenings(openings, world({
    'demo/binary_sensor.a': s('off'), 'demo/binary_sensor.b': s('unavailable'), 'demo/binary_sensor.c': s('on'), 'demo/binary_sensor.d': s('unknown'),
  }))
  assert.deepEqual(check.open, ['demo/binary_sensor.c'])
  assert.deepEqual(check.unknown, ['demo/binary_sensor.b', 'demo/binary_sensor.d', 'demo/binary_sensor.e'], 'e is not in the store at all')
  assert.deepEqual(openIds(openings, world({ 'demo/binary_sensor.c': s('on') })), ['demo/binary_sensor.c'])
})

test('no stream yet (empty store): every configured opening is unknown, none is open', () => {
  const openings = [{ entity: 'demo/binary_sensor.a' }, { entity: 'demo/binary_sensor.b' }]
  assert.deepEqual(checkOpenings(openings, world({})), { open: [], unknown: ['demo/binary_sensor.a', 'demo/binary_sensor.b'] })
})

test('a dead smoke detector never reads as ok (it is a problem), also one that is missing from the store', () => {
  assert.equal(detectorLevel(detector, world({ 'demo/binary_sensor.smoke': s('unknown') })), 'problem')
  assert.equal(detectorLevel(detector, world({})), 'problem')
  assert.equal(smokeLevel([detector], world({ 'demo/binary_sensor.smoke': s('unavailable') })), 'problem')
})

test('a detector row: fire, offline, problem, partly unknown, ok - in that order', () => {
  const quiet = { 'demo/binary_sensor.smoke': s('off'), 'demo/binary_sensor.fault': s('off'), 'demo/binary_sensor.online': s('on', { device_class: 'connectivity' }) }
  assert.equal(detectorRow(detector, world(quiet)), 'ok')
  for (const gone of [s('unavailable'), s('unknown')]) {
    assert.equal(detectorRow(detector, world({ ...quiet, 'demo/binary_sensor.fault': gone })), 'partly_unknown')
  }
  const { 'demo/binary_sensor.fault': _missing, ...without } = quiet
  assert.equal(detectorRow(detector, world(without)), 'partly_unknown')
  // the level, and with it badge and shield, stays as before
  assert.equal(detectorLevel(detector, world(without)), 'ok')
  assert.equal(detectorRow(detector, world({ ...without, 'demo/binary_sensor.online': s('off', { device_class: 'connectivity' }) })), 'problem')
  assert.equal(detectorRow(detector, world({ ...quiet, 'demo/binary_sensor.smoke': s('unavailable') })), 'offline')
  assert.equal(detectorRow(detector, world({ ...without, 'demo/binary_sensor.smoke': s('on') })), 'fire')
})
