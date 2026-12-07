import test from 'node:test'
import assert from 'node:assert/strict'
import { needsList, patchSearch, resolveAddress } from '../app/ui/react/dash/location'

const one = [{ id: 'haus' }]
const two = [{ id: 'haus' }, { id: 'technik' }]

test('?legacy=1 is the old wall, whatever else is there', () => {
  assert.deepEqual(resolveAddress('?legacy=1', null), { kind: 'legacy' })
  assert.deepEqual(resolveAddress('?legacy=1&dashboard=haus', two), { kind: 'legacy' })
})

test('?dashboard=<id> with and without a view, and kiosk', () => {
  assert.deepEqual(resolveAddress('?dashboard=haus', null), { kind: 'dashboard', id: 'haus', view: null, kiosk: false })
  assert.deepEqual(resolveAddress('?dashboard=haus&view=garten&kiosk=1', null), { kind: 'dashboard', id: 'haus', view: 'garten', kiosk: true })
})

test('?dashboard wins over ?overview', () => {
  assert.equal(resolveAddress('?dashboard=haus&overview=1', one).kind, 'dashboard')
})

test('no dashboard: wait for the list', () => {
  assert.deepEqual(resolveAddress('', null), { kind: 'loading' })
  assert.deepEqual(resolveAddress('?kiosk=1', null), { kind: 'loading' })
})

test('exactly one dashboard opens it, unless ?overview=1', () => {
  assert.deepEqual(resolveAddress('', one), { kind: 'redirect', id: 'haus' })
  assert.deepEqual(resolveAddress('?overview=1', one), { kind: 'overview' })
})

test('none or several: the overview', () => {
  assert.deepEqual(resolveAddress('', []), { kind: 'overview' })
  assert.deepEqual(resolveAddress('', two), { kind: 'overview' })
})

test('?overview=1 needs no list to be decided', () => {
  assert.deepEqual(resolveAddress('?overview=1', null), { kind: 'overview' })
})

test('which addresses need the list', () => {
  assert.equal(needsList(''), true)
  assert.equal(needsList('?overview=1'), true)
  assert.equal(needsList('?dashboard=haus'), false)
  assert.equal(needsList('?legacy=1'), false)
})

test('patchSearch keeps the other keys and removes on null', () => {
  assert.equal(patchSearch('?dashboard=haus&kiosk=1', { view: 'garten' }), '?dashboard=haus&kiosk=1&view=garten')
  assert.equal(patchSearch('?dashboard=haus&view=a', { view: 'b' }), '?dashboard=haus&view=b')
  assert.equal(patchSearch('?dashboard=haus', { dashboard: null }), '')
  assert.equal(patchSearch('?lang=de', { overview: '1' }), '?lang=de&overview=1')
})
