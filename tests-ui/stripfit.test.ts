import test from 'node:test'
import assert from 'node:assert/strict'
import { FIT_LEVELS, fitLevel } from '../app/ui/react/dash/layout/useStripFit'

test('the header strip steps down only as far as it must', () => {
  assert.equal(fitLevel(() => false), 0)
  assert.equal(fitLevel((l) => l < 1), 1)
  assert.equal(fitLevel((l) => l < 2), 2)
  assert.equal(fitLevel(() => true), FIT_LEVELS)
})
