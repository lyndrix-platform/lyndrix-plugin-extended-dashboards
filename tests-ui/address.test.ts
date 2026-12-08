import test from 'node:test'
import assert from 'node:assert/strict'
import { isBareKiosk, needsList, patchSearch, resolveAddress } from '../app/ui/react/dash/location'
import { legacyWallRetry } from '../app/ui/react/dash/useDashboard'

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

// ─── the address of a wall tablet from before the dashboards ──

test('bare kiosk address, old wall set up: the old wall, whatever the list says', () => {
  for (const list of [null, [], one, two]) {
    assert.deepEqual(resolveAddress('?kiosk=1', list, true), { kind: 'legacy' })
    assert.deepEqual(resolveAddress('?kiosk=1&client=tablet-flur', list, true), { kind: 'legacy' })
  }
})

test('bare kiosk address, old wall not set up: decided by the list as without kiosk', () => {
  assert.deepEqual(resolveAddress('?kiosk=1', null, false), { kind: 'loading' })
  assert.deepEqual(resolveAddress('?kiosk=1', one, false), { kind: 'redirect', id: 'haus' })
  assert.deepEqual(resolveAddress('?kiosk=1&client=tablet-flur', two, false), { kind: 'overview' })
})

test('bare kiosk address, answer still open: wait, even when the list is already there', () => {
  assert.deepEqual(resolveAddress('?kiosk=1', one, null), { kind: 'loading' })
  assert.deepEqual(resolveAddress('?kiosk=1', two, null), { kind: 'loading' })
})

test('kiosk with a dashboard: that dashboard, whether or not the old wall is set up', () => {
  for (const wall of [true, false, null]) {
    assert.deepEqual(resolveAddress('?dashboard=haus&kiosk=1', null, wall), { kind: 'dashboard', id: 'haus', view: null, kiosk: true })
    assert.deepEqual(resolveAddress('?dashboard=haus&kiosk=1&client=tablet-flur', two, wall), { kind: 'dashboard', id: 'haus', view: null, kiosk: true })
  }
})

test('the old wall is only the answer to a bare kiosk address', () => {
  assert.deepEqual(resolveAddress('', one, true), { kind: 'redirect', id: 'haus' })
  assert.deepEqual(resolveAddress('', two, true), { kind: 'overview' })
  assert.deepEqual(resolveAddress('?kiosk=1&overview=1', two, true), { kind: 'overview' })
  assert.equal(resolveAddress('?kiosk=1&manage=1', two, true).kind, 'manage')
})

test('which addresses ask whether the old wall is set up', () => {
  assert.equal(isBareKiosk('?kiosk=1'), true)
  assert.equal(isBareKiosk('?kiosk=1&client=tablet-flur'), true)
  assert.equal(isBareKiosk(''), false)
  assert.equal(isBareKiosk('?client=tablet-flur'), false)
  assert.equal(isBareKiosk('?kiosk=1&dashboard=haus'), false)
  assert.equal(isBareKiosk('?kiosk=1&overview=1'), false)
  assert.equal(isBareKiosk('?kiosk=1&manage=1'), false)
  assert.equal(isBareKiosk('?kiosk=1&legacy=1'), false)
})

test('a failed old-wall question is asked again; 403 is an answer, 401 leaves it to the login redirect', () => {
  const mid = () => 0.5
  assert.equal(legacyWallRetry({ status: 403, code: 'forbidden' }, 0, mid), 'no')
  assert.equal(legacyWallRetry({ status: 401, code: 'unauthorized' }, 0, mid), 'stop')
  for (const failure of [{ status: 0, code: 'network' }, { status: 0, code: 'timeout' }, { status: 503, code: 'not_ready' }, { status: 500, code: 'internal' }, { status: 404, code: 'not_found' }, { status: 429, code: 'rate_limited' }]) {
    const wait = legacyWallRetry(failure, 0, mid)
    assert.ok(typeof wait === 'number' && wait >= 1000, `${failure.status} ${failure.code} is retried`)
  }
  // the waits grow and stay bounded
  const first = legacyWallRetry({ status: 0, code: 'network' }, 0, mid) as number
  const later = legacyWallRetry({ status: 0, code: 'network' }, 20, mid) as number
  assert.ok(later > first && later <= 5 * 60_000)
})
