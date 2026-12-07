import test from 'node:test'
import assert from 'node:assert/strict'
import { DashApiError, dashApi, setUnauthorizedHandler } from '../app/ui/react/dash/api'
import { dropUnsaved, keepUnsaved, readUnsaved, unsavedKey } from '../app/ui/react/dash/manage/unsaved'

const memory = () => {
  const m = new Map<string, string>()
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), removeItem: (k: string) => void m.delete(k), m }
}

test('an unsaved copy is keyed by source and path and read back', () => {
  const store = memory()
  keepUnsaved('local', 'a/b.yaml', { text: 'x: 1', revision: 3, hash: 'h', at: 5 }, store)
  keepUnsaved('git', 'a/b.yaml', { text: 'other', revision: 1, hash: null, at: 6 }, store)
  assert.ok(store.m.has(unsavedKey('local', 'a/b.yaml')))
  assert.deepEqual(readUnsaved('local', 'a/b.yaml', store), { text: 'x: 1', revision: 3, hash: 'h', at: 5 })
  assert.equal(readUnsaved('git', 'a/b.yaml', store)?.hash, null)
  dropUnsaved('local', 'a/b.yaml', store)
  assert.equal(readUnsaved('local', 'a/b.yaml', store), null)
  assert.equal(readUnsaved('git', 'a/b.yaml', store)?.text, 'other')
})

test('a broken or foreign stored value is ignored', () => {
  const store = memory()
  store.setItem(unsavedKey('s', 'p'), 'not json')
  assert.equal(readUnsaved('s', 'p', store), null)
  store.setItem(unsavedKey('s', 'p'), JSON.stringify({ text: 1 }))
  assert.equal(readUnsaved('s', 'p', store), null)
  assert.equal(readUnsaved('s', 'p', null), null)
})

test('a 401 is held back when the handler claims it, and redirects when it does not', async () => {
  const g = globalThis as unknown as Record<string, unknown>
  const store = memory()
  store.setItem('lyndrix_token', 't')
  const pushed: string[] = []
  const win = {
    setTimeout: (fn: () => void, ms: number) => setTimeout(fn, ms), clearTimeout: (id: number) => clearTimeout(id),
    history: { pushState: (_s: unknown, _t: string, url: string) => void pushed.push(url) },
    dispatchEvent: () => true,
  }
  const saved = { window: g.window, localStorage: g.localStorage, fetch: g.fetch, PopStateEvent: g.PopStateEvent }
  g.window = win
  g.localStorage = store
  g.PopStateEvent = class {}
  g.fetch = async () => new Response('{}', { status: 401 })
  try {
    let claim = true
    const release = setUnauthorizedHandler(() => claim)
    await assert.rejects(dashApi.validate({ text: 'x', path: 'a.yaml' }), (e: unknown) => e instanceof DashApiError && e.status === 401)
    assert.deepEqual(pushed, [])
    assert.equal(store.getItem('lyndrix_token'), 't')
    claim = false
    await assert.rejects(dashApi.validate({ text: 'x', path: 'a.yaml' }))
    assert.deepEqual(pushed, ['/login'])
    assert.equal(store.getItem('lyndrix_token'), null)
    release()
  } finally {
    Object.assign(g, saved)
  }
})
