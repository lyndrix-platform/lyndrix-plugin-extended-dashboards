import test from 'node:test'
import assert from 'node:assert/strict'
import { dashboardSearch, isKiosk, needsList, patchSearch, resolveAddress } from '../app/ui/react/dash/location'
import { listRetryDelay } from '../app/ui/react/dash/useDashboard'

const one = [{ id: 'haus' }]
const two = [{ id: 'haus' }, { id: 'technik' }]

test('?legacy=1 names nothing any more: the address is read as if it were not there', () => {
  assert.deepEqual(resolveAddress('?legacy=1', null), { kind: 'loading' })
  assert.deepEqual(resolveAddress('?legacy=1', one), { kind: 'redirect', id: 'haus' })
  assert.deepEqual(resolveAddress('?legacy=1', two), { kind: 'overview' })
  assert.deepEqual(resolveAddress('?legacy=1&dashboard=haus', two), { kind: 'dashboard', id: 'haus', view: null, kiosk: false })
  assert.equal(resolveAddress('?legacy=1&manage=1', two).kind, 'manage')
  assert.equal(needsList('?legacy=1'), true)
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
  assert.equal(needsList('?manage=1'), false)
})

test('patchSearch keeps the other keys and removes on null', () => {
  assert.equal(patchSearch('?dashboard=haus&kiosk=1', { view: 'garten' }), '?dashboard=haus&kiosk=1&view=garten')
  assert.equal(patchSearch('?dashboard=haus&view=a', { view: 'b' }), '?dashboard=haus&view=b')
  assert.equal(patchSearch('?dashboard=haus', { dashboard: null }), '')
  assert.equal(patchSearch('?lang=de', { overview: '1' }), '?lang=de&overview=1')
})

// ─── the address of a wall tablet: ?kiosk=1&client=<tablet>, naming no dashboard ──

const TABLET = '?kiosk=1&client=tablet-flur'

/** What the root component does with an address: follow redirects the way it writes them. */
function land(search: string, list: { id: string }[]): { search: string; address: ReturnType<typeof resolveAddress> } {
  const address = resolveAddress(search, list)
  return address.kind === 'redirect' ? land(dashboardSearch(address.id, search), list) : { search, address }
}

test('wall tablet, one visible dashboard: that dashboard as a kiosk, the tablet keeps its name', () => {
  const { search, address } = land(TABLET, one)
  assert.deepEqual(address, { kind: 'dashboard', id: 'haus', view: null, kiosk: true })
  const params = new URLSearchParams(search)
  assert.equal(params.get('kiosk'), '1')
  assert.equal(params.get('client'), 'tablet-flur')
  assert.equal(params.get('dashboard'), 'haus')
})

test('wall tablet, none or several dashboards: the overview, and its links open a kiosk with the same name', () => {
  assert.deepEqual(land(TABLET, []).address, { kind: 'overview' })
  assert.deepEqual(land(TABLET, two).address, { kind: 'overview' })
  const picked = dashboardSearch('technik', TABLET)
  assert.deepEqual(resolveAddress(picked, two), { kind: 'dashboard', id: 'technik', view: null, kiosk: true })
  assert.equal(new URLSearchParams(picked).get('client'), 'tablet-flur')
})

test('wall tablet, list not there yet: wait for it', () => {
  assert.deepEqual(resolveAddress(TABLET, null), { kind: 'loading' })
  assert.deepEqual(resolveAddress('?kiosk=1', null), { kind: 'loading' })
})

test('a link to a dashboard keeps the other keys and drops what named another page', () => {
  assert.equal(dashboardSearch('haus'), '?dashboard=haus')
  assert.equal(dashboardSearch('haus', '?overview=1&lang=de'), '?lang=de&dashboard=haus')
  assert.equal(dashboardSearch('technik', '?dashboard=haus&view=garten&kiosk=1'), '?dashboard=technik&kiosk=1')
  assert.equal(dashboardSearch('a b', ''), '?dashboard=a+b')
  assert.equal(new URLSearchParams(dashboardSearch('a b', '')).get('dashboard'), 'a b')
})

test('kiosk with a dashboard: that dashboard', () => {
  assert.deepEqual(resolveAddress('?dashboard=haus&kiosk=1', null), { kind: 'dashboard', id: 'haus', view: null, kiosk: true })
  assert.deepEqual(resolveAddress('?dashboard=haus&kiosk=1&client=tablet-flur', two), { kind: 'dashboard', id: 'haus', view: null, kiosk: true })
  assert.deepEqual(resolveAddress('?kiosk=1&overview=1', two), { kind: 'overview' })
  assert.equal(resolveAddress('?kiosk=1&manage=1', two).kind, 'manage')
})

test('which addresses are a kiosk', () => {
  assert.equal(isKiosk('?kiosk=1'), true)
  assert.equal(isKiosk(TABLET), true)
  assert.equal(isKiosk('?kiosk=1&dashboard=haus'), true)
  assert.equal(isKiosk(''), false)
  assert.equal(isKiosk('?client=tablet-flur'), false)
  assert.equal(isKiosk('?kiosk=0'), false)
})

test('a kiosk asks for the list again by itself, whatever went wrong; 401 leaves it to the login redirect', () => {
  const mid = () => 0.5
  assert.equal(listRetryDelay({ status: 401, code: 'unauthorized' }, 0, true, mid), null)
  for (const failure of [{ status: 0, code: 'network' }, { status: 0, code: 'timeout' }, { status: 503, code: 'not_ready' }, { status: 500, code: 'internal' }, { status: 403, code: 'forbidden' }, { status: 429, code: 'rate_limited' }]) {
    const wait = listRetryDelay(failure, 0, true, mid)
    assert.ok(typeof wait === 'number' && wait >= 1000, `${failure.status} ${failure.code} is retried`)
  }
  // the waits grow and stay bounded
  const first = listRetryDelay({ status: 0, code: 'network' }, 0, true, mid) as number
  const later = listRetryDelay({ status: 0, code: 'network' }, 20, true, mid) as number
  assert.ok(later > first && later <= 5 * 60_000)
})

test('outside a kiosk the list is asked again only when the user says so', () => {
  for (const failure of [{ status: 0, code: 'network' }, { status: 503, code: 'not_ready' }, { status: 403, code: 'forbidden' }]) {
    assert.equal(listRetryDelay(failure, 0, false), null)
  }
})
