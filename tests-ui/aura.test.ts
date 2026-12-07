import test from 'node:test'
import assert from 'node:assert/strict'
import { auraPhase, phaseByClock } from '../app/ui/react/dash/layout/auraPhase'

const off = { day: false, evening: false, night: false, sleeping: false }

test('the clock decides without a house mode', () => {
  assert.equal(phaseByClock(5), 'night')
  assert.equal(phaseByClock(6), 'day')
  assert.equal(phaseByClock(16), 'day')
  assert.equal(phaseByClock(17), 'evening')
  assert.equal(phaseByClock(22), 'night')
})

test('the option icon of the house mode wins over helpers and clock', () => {
  assert.equal(auraPhase({ optionIcon: 'bedtime', on: { ...off, day: true }, hour: 12 }), 'night')
  assert.equal(auraPhase({ optionIcon: 'wb_twilight', on: off, hour: 12 }), 'evening')
  assert.equal(auraPhase({ optionIcon: 'light_mode', on: off, hour: 23 }), 'day')
})

test('an unknown icon falls through to the helpers, then the clock', () => {
  assert.equal(auraPhase({ optionIcon: 'star', on: { ...off, evening: true }, hour: 12 }), 'evening')
  assert.equal(auraPhase({ optionIcon: undefined, on: { ...off, sleeping: true, day: true }, hour: 12 }), 'night')
  assert.equal(auraPhase({ optionIcon: undefined, on: off, hour: 19 }), 'evening')
})
