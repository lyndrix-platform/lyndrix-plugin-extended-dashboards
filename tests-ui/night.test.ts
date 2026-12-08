import test from 'node:test'
import assert from 'node:assert/strict'
import { nightActive, readNight } from '../app/ui/react/dash/features/night/logic'

const at = (hour: number, minute = 0) => new Date(2026, 0, 15, hour, minute)
const base = readNight({ night: { start: '22:30', end: '06:00', system_modes: ['Schlafen'], mode_entity: 'demo/input_boolean.night' } })!

test('readNight fills in defaults and keeps at most three values', () => {
  assert.equal(readNight({}), null)
  const empty = readNight({ night: {} })!
  assert.equal(empty.brightness, 2)
  assert.equal(empty.wakeSeconds, 30)
  assert.deepEqual(empty.systemModes, [])
  const many = readNight({ night: { values: [1, 2, 3, 4].map((n) => ({ entity: `demo/sensor.v${n}` })) } })!
  assert.equal(many.values.length, 3)
  assert.equal(many.values[0].icon, 'info')
})

test('night while the helper is on', () => {
  assert.equal(nightActive(base, { helper: 'on', houseMode: 'Tag', now: at(12) }), true)
  assert.equal(nightActive(base, { helper: 'off', houseMode: 'Tag', now: at(12) }), false)
})

test('night while the house mode is one of the listed options', () => {
  assert.equal(nightActive(base, { helper: 'off', houseMode: 'Schlafen', now: at(12) }), true)
  assert.equal(nightActive(base, { helper: 'off', houseMode: 'Nacht', now: at(12) }), false)
  assert.equal(nightActive(base, { helper: undefined, houseMode: undefined, now: at(12) }), false)
})

test('night inside the clock window, also across midnight', () => {
  const none = { helper: undefined, houseMode: undefined }
  assert.equal(nightActive(base, { ...none, now: at(23) }), true)
  assert.equal(nightActive(base, { ...none, now: at(3) }), true)
  assert.equal(nightActive(base, { ...none, now: at(6) }), false)
  assert.equal(nightActive(base, { ...none, now: at(22, 29) }), false)
  assert.equal(nightActive(base, { ...none, now: at(22, 30) }), true)
})

test('a window needs both ends', () => {
  const half = readNight({ night: { start: '22:00' } })!
  assert.equal(nightActive(half, { helper: undefined, houseMode: undefined, now: at(23) }), false)
})

test('jarvisLine: live while listening, quiet when muted or off', async () => {
  const { jarvisLine } = await import('../app/ui/react/dash/features/night/logic')
  assert.deepEqual(jarvisLine({ phase: 'listening', muted: false, followup: false }), { live: true, key: 'jarvis.state.listening' })
  assert.deepEqual(jarvisLine({ phase: 'listening', muted: false, followup: true }), { live: true, key: 'jarvis.state.followup' })
  assert.deepEqual(jarvisLine({ phase: 'idle', muted: true, followup: false }), { live: false, key: 'jarvis.state.muted' })
  assert.deepEqual(jarvisLine({ phase: 'off', muted: false, followup: false }), { live: false, key: 'jarvis.offline' })
  assert.deepEqual(jarvisLine({ phase: 'error', muted: true, followup: false }), { live: false, key: 'jarvis.offline' })
  assert.deepEqual(jarvisLine({ phase: 'connecting', muted: false, followup: false }), { live: false, key: 'jarvis.offline' })
})
