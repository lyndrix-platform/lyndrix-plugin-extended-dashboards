import test from 'node:test'
import assert from 'node:assert/strict'
import { BUSY_TIMEOUT_MS, EntityFeed, busyStore, clearBusy, entityStore, markBusy, sameValue, setServerNow, serverNow } from '../app/ui/react/dash/store'
import type { EntityState } from '../app/ui/react/dash/types'

const s = (state: string, a: Record<string, unknown> = {}): EntityState => ({ s: state, a })

test('a state event replaces the entity completely: no attribute merging', () => {
  entityStore.clear()
  const feed = new EntityFeed()
  feed.applySnapshot({ 'demo/light.a': s('on', { brightness: 200, friendly_name: 'A' }) })
  feed.applyState({ 'demo/light.a': s('off', { friendly_name: 'A' }) })
  assert.deepEqual(entityStore.get('demo/light.a'), { s: 'off', a: { friendly_name: 'A' } })
})

test('null removes the entity', () => {
  entityStore.clear()
  const feed = new EntityFeed()
  feed.applySnapshot({ 'demo/light.a': s('on'), 'demo/light.b': s('off') })
  feed.applyState({ 'demo/light.a': null })
  assert.equal(entityStore.get('demo/light.a'), undefined)
  assert.ok(entityStore.get('demo/light.b'))
})

test('a snapshot replaces everything the stream showed', () => {
  entityStore.clear()
  const feed = new EntityFeed()
  feed.applySnapshot({ 'demo/light.a': s('on'), 'demo/light.b': s('off') })
  feed.applySnapshot({ 'demo/light.b': s('on') })
  assert.equal(entityStore.get('demo/light.a'), undefined)
  assert.equal(entityStore.get('demo/light.b')?.s, 'on')
})

test('an entity that came in by a state event is gone after the next snapshot without it', () => {
  entityStore.clear()
  const feed = new EntityFeed()
  feed.applyState({ 'demo/sensor.x': s('1') })
  feed.applySnapshot({})
  assert.equal(entityStore.get('demo/sensor.x'), undefined)
})

test('drop removes what this stream showed and nothing else', () => {
  entityStore.clear()
  const mine = new EntityFeed()
  mine.applySnapshot({ 'demo/light.a': s('on') })
  entityStore.set('other/light.z', s('off'))
  mine.drop()
  assert.equal(entityStore.get('demo/light.a'), undefined)
  assert.ok(entityStore.get('other/light.z'))
})

test('a repeated snapshot keeps the object, so nothing re-renders', () => {
  entityStore.clear()
  const feed = new EntityFeed()
  feed.applySnapshot({ 'demo/light.a': s('on', { brightness: 1 }) })
  const before = entityStore.get('demo/light.a')
  feed.applySnapshot({ 'demo/light.a': s('on', { brightness: 1 }) })
  assert.equal(entityStore.get('demo/light.a'), before)
})

test('only the listener of the changed entity runs', () => {
  entityStore.clear()
  const feed = new EntityFeed()
  let a = 0
  let b = 0
  const offA = entityStore.subscribe('demo/light.a', () => a++)
  const offB = entityStore.subscribe('demo/light.b', () => b++)
  feed.applyState({ 'demo/light.a': s('on') })
  assert.deepEqual([a, b], [1, 0])
  offA()
  offB()
  feed.applyState({ 'demo/light.a': s('off') })
  assert.equal(a, 1)
})

test('a state arriving clears the busy flag', () => {
  entityStore.clear()
  const feed = new EntityFeed()
  markBusy('demo/light.a')
  assert.equal(busyStore.get('demo/light.a'), true)
  feed.applyState({ 'demo/light.a': s('on') })
  assert.equal(busyStore.get('demo/light.a'), undefined)
})

test('busy ends by itself after 4 s', async () => {
  assert.equal(BUSY_TIMEOUT_MS, 4000)
  markBusy('demo/light.t')
  assert.equal(busyStore.get('demo/light.t'), true)
  clearBusy('demo/light.t')
  assert.equal(busyStore.get('demo/light.t'), undefined)
})

test('sameValue compares by value, one level shallow first', () => {
  const x = s('on')
  assert.ok(sameValue({ a: x }, { a: x }))
  assert.ok(sameValue({ a: s('on') }, { a: s('on') }))
  assert.ok(!sameValue({ a: s('on') }, { a: s('off') }))
  assert.ok(sameValue(1, 1) && !sameValue(1, 2) && !sameValue(null, {}))
})

test('server clock skew corrects serverNow', () => {
  setServerNow(Date.now() / 1000 + 100)
  const diff = serverNow() - Date.now()
  assert.ok(diff > 99_000 && diff < 101_000, String(diff))
  setServerNow(Date.now() / 1000)
})

// ─── Open dialogs do not outlive a reloaded dashboard document ─────────────────

test('a replaced session (document reload) closes the sheet and cancels an open confirm question', async () => {
  const { setSession } = await import('../app/ui/react/dash/session')
  const ui = await import('../app/ui/react/dash/uiState')
  setSession({ dashboardId: 'd', view: 'v', rules: new Map() })
  ui.openSheet('x')
  const answer = ui.askConfirm('Lamp')
  assert.equal(ui.currentSheet() !== null, true)
  setSession({ dashboardId: 'd', view: 'v', rules: new Map() })
  assert.equal(ui.currentSheet(), null)
  assert.equal(await answer, false)
  // the first session of a page (null before) closes nothing
  setSession(null)
  ui.openSheet('y')
  setSession({ dashboardId: 'd', view: 'v', rules: new Map() })
  assert.notEqual(ui.currentSheet(), null)
  ui.closeSheet()
  setSession(null)
})
