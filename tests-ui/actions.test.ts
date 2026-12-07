import test from 'node:test'
import assert from 'node:assert/strict'
import { call } from '../app/ui/react/dash/actions'
import { setSession } from '../app/ui/react/dash/session'
import { BUSY_TIMEOUT_MS, EntityFeed, busyStore, linkStore } from '../app/ui/react/dash/store'
import { currentToast as kvToast, dismissToast } from '../app/ui/react/dash/uiState'

// Minimal browser surface for the fetch client.
const g = globalThis as unknown as Record<string, unknown>
g.window = globalThis
g.localStorage = { getItem: () => null, removeItem: () => {} }

const ENTITY = 'demo/light.a'
const sent: string[] = []
let reply: () => Response | Promise<Response> = () => new Response('{}', { status: 200 })
g.fetch = async (url: string) => {
  sent.push(String(url))
  return reply()
}
const errorBody = (status: number, code: string) =>
  new Response(JSON.stringify({ error: { code, message: code } }), { status, headers: { 'Content-Type': 'application/json' } })

function setup(phase: 'open' | 'retrying' | 'connecting') {
  sent.length = 0
  dismissToast()
  linkStore.set({ phase } as never)
  setSession({ dashboardId: 'd', view: 'v', rules: new Map() })
}

test('an action is sent while the stream is not open, and the busy marker ends after 4 s', async () => {
  // Capture timers instead of waiting: the busy marker's timeout is the only thing that can end it here.
  const realSetTimeout = globalThis.setTimeout
  const pending: { fn: () => void; ms: number }[] = []
  ;(globalThis as unknown as { setTimeout: unknown }).setTimeout = (fn: () => void, ms: number) => { pending.push({ fn, ms }); return pending.length }
  try {
    await busyScenario(pending)
  } finally {
    globalThis.setTimeout = realSetTimeout
  }
})

async function busyScenario(pending: { fn: () => void; ms: number }[]) {
  setup('retrying')
  assert.equal(await call(ENTITY, 'turn_on'), true)
  assert.equal(sent.length, 1)
  assert.ok(/\/dashboards\/d\/action$/.test(sent[0]))
  assert.equal(busyStore.get(ENTITY), true)
  const busyTimer = pending.find((p) => p.ms === BUSY_TIMEOUT_MS)
  if (!busyTimer) throw new Error('the busy marker has a timeout')
  busyTimer.fn()
  assert.equal(busyStore.get(ENTITY), undefined)
}

test('503 not_connected: "not reachable" toast, busy ends at once, no retry', async () => {
  setup('connecting')
  reply = () => errorBody(503, 'not_connected')
  assert.equal(await call(ENTITY, 'turn_on'), false)
  assert.equal(sent.length, 1)
  assert.equal(busyStore.get(ENTITY), undefined)
  assert.equal(kvToast()?.key, 'dash.errors.not_connected')
  await new Promise((r) => setTimeout(r, 20))
  assert.equal(sent.length, 1)
})

test('a network failure: "network" toast, busy ends, nothing retried', async () => {
  setup('retrying')
  reply = () => { throw new TypeError('failed to fetch') }
  assert.equal(await call(ENTITY, 'turn_on'), false)
  assert.equal(sent.length, 1)
  assert.equal(busyStore.get(ENTITY), undefined)
  assert.equal(kvToast()?.key, 'dash.errors.network')
})

test('a read-only entity is still refused locally, before any request', async () => {
  setup('open')
  setSession({ dashboardId: 'd', view: 'v', rules: new Map([[ENTITY, { controllable: true, readonly: true, confirm: false, actions: null }]]) })
  assert.equal(await call(ENTITY, 'turn_on'), false)
  assert.equal(sent.length, 0)
})

const withBody = (status: number, code: string, detail?: string) =>
  new Response(JSON.stringify({ error: { code, message: code, detail } }), { status, headers: { 'Content-Type': 'application/json' } })

test('the toast text per failure: unreachable / credentials / rejected / network', async () => {
  const cases: [() => Response, string][] = [
    [() => withBody(503, 'not_connected'), 'dash.errors.not_connected'],
    [() => withBody(503, 'not_connected', 'auth_failed'), 'dash.errors.auth_failed'],
    [() => withBody(502, 'rejected'), 'dash.errors.rejected'],
    [() => { throw new TypeError('failed to fetch') }, 'dash.errors.network'],
  ]
  for (const [make, key] of cases) {
    setup('open')
    reply = make
    assert.equal(await call(ENTITY, 'turn_on'), false)
    assert.equal(kvToast()?.key, key)
    assert.equal(busyStore.get(ENTITY), undefined)
  }
})

test('busy lasts until the request settles; a state on the stream does not end it; a second tap sends nothing', async () => {
  setup('open')
  let release: (r: Response) => void = () => {}
  reply = () => new Promise<Response>((resolve) => { release = resolve })
  const first = call(ENTITY, 'turn_on')
  await new Promise((r) => setTimeout(r, 10))
  assert.equal(busyStore.get(ENTITY), true)
  assert.equal(await call(ENTITY, 'turn_off'), false)
  assert.equal(sent.length, 1)
  new EntityFeed().applyState({ [ENTITY]: { s: 'on', a: {} } })
  assert.equal(busyStore.get(ENTITY), true, 'a state does not end the marker while the request is open')
  release(new Response('{}', { status: 200 }))
  assert.equal(await first, true)
  assert.equal(busyStore.get(ENTITY), true, 'held for the stream after the request settled')
  new EntityFeed().applyState({ [ENTITY]: { s: 'off', a: {} } })
  assert.equal(busyStore.get(ENTITY), undefined)
  reply = () => new Response('{}', { status: 200 })
  assert.equal(await call(ENTITY, 'turn_on'), true, 'after it settled the entity can be switched again')
  new EntityFeed().applyState({ [ENTITY]: { s: 'on', a: {} } })
})
