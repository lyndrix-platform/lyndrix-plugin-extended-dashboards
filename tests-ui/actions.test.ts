import test from 'node:test'
import assert from 'node:assert/strict'
import { STOP_LIKE, call } from '../app/ui/react/dash/actions'
import { setSession } from '../app/ui/react/dash/session'
import { BUSY_TIMEOUT_MS, EntityFeed, busyStore, linkStore } from '../app/ui/react/dash/store'
import { answerConfirm, currentToast as kvToast, dismissToast } from '../app/ui/react/dash/uiState'

// Minimal browser surface for the fetch client.
const g = globalThis as unknown as Record<string, unknown>
g.window = globalThis
g.localStorage = { getItem: () => null, removeItem: () => {} }

const ENTITY = 'demo/light.a'
const sent: string[] = []
/** Parsed JSON bodies of the requests, in the order they were sent. */
const bodies: Record<string, unknown>[] = []
let reply: (body: Record<string, unknown>) => Response | Promise<Response> = () => new Response('{}', { status: 200 })
g.fetch = async (url: string, init?: { body?: string }) => {
  sent.push(String(url))
  const body = init?.body ? (JSON.parse(init.body) as Record<string, unknown>) : {}
  bodies.push(body)
  return reply(body)
}
const errorBody = (status: number, code: string) =>
  new Response(JSON.stringify({ error: { code, message: code } }), { status, headers: { 'Content-Type': 'application/json' } })

function setup(phase: 'open' | 'retrying' | 'connecting') {
  sent.length = 0
  bodies.length = 0
  reply = () => new Response('{}', { status: 200 })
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

test('busy lasts until the request settles; a state on the stream does not end it; a second tap waits behind it', async () => {
  setup('open')
  let release: (r: Response) => void = () => {}
  reply = () => new Promise<Response>((resolve) => { release = resolve })
  const first = call(ENTITY, 'turn_on')
  await new Promise((r) => setTimeout(r, 10))
  assert.equal(busyStore.get(ENTITY), true)
  const second = call(ENTITY, 'turn_on', { brightness_pct: 30 })
  assert.equal(sent.length, 1, 'the second intent waits, it is not sent in parallel')
  new EntityFeed().applyState({ [ENTITY]: { s: 'on', a: {} } })
  assert.equal(busyStore.get(ENTITY), true, 'a state does not end the marker while the request is open')
  reply = () => new Response('{}', { status: 200 })
  release(new Response('{}', { status: 200 }))
  assert.equal(await first, true)
  assert.equal(await second, true)
  assert.equal(sent.length, 2)
  assert.equal(busyStore.get(ENTITY), true, 'held for the stream after the request settled')
  new EntityFeed().applyState({ [ENTITY]: { s: 'off', a: {} } })
  assert.equal(busyStore.get(ENTITY), undefined)
  reply = () => new Response('{}', { status: 200 })
  assert.equal(await call(ENTITY, 'turn_on'), true, 'after it settled the entity can be switched again')
  new EntityFeed().applyState({ [ENTITY]: { s: 'on', a: {} } })
})

// ─── One request per entity: latest intent wins, stops bypass ───────────────────

/** A reply the test settles by hand; `waiting` lists the requests that have not been answered yet. */
function manualReplies() {
  const waiting: (((r: Response) => void) & { fail: (e: unknown) => void })[] = []
  reply = () => new Promise<Response>((resolve, reject) => { waiting.push(Object.assign((r: Response) => resolve(r), { fail: reject })) })
  return waiting
}
const ok = () => new Response('{}', { status: 200 })
const tick = () => new Promise((r) => setTimeout(r, 5))

test('latest wins: intermediate intents are replaced (resolve false, no toast), the last one is sent when the first settles', async () => {
  setup('open')
  const waiting = manualReplies()
  const first = call(ENTITY, 'turn_on', { rgb_color: [1, 1, 1] })
  const b = call(ENTITY, 'turn_on', { rgb_color: [2, 2, 2] })
  const c = call(ENTITY, 'turn_on', { rgb_color: [3, 3, 3] })
  assert.equal(await b, false, 'a replaced intent resolves false')
  assert.equal(kvToast(), null, 'and says nothing')
  await tick()
  assert.equal(bodies.length, 1)
  reply = ok
  waiting[0](ok())
  assert.equal(await first, true)
  assert.equal(await c, true)
  assert.deepEqual(bodies.map((x) => x.data), [{ rgb_color: [1, 1, 1] }, { rgb_color: [3, 3, 3] }])
  assert.equal(busyStore.get(ENTITY), true)
  new EntityFeed().applyState({ [ENTITY]: { s: 'on', a: {} } })
})

test('the busy marker stays on until the last queued intent settled', async () => {
  setup('open')
  const waiting = manualReplies()
  const first = call(ENTITY, 'turn_on', { brightness_pct: 10 })
  const second = call(ENTITY, 'turn_on', { brightness_pct: 20 })
  await tick()
  waiting[0](ok())
  await first
  await tick()
  assert.equal(busyStore.get(ENTITY), true)
  assert.equal(waiting.length, 2, 'the queued intent is now the open request')
  waiting[1](errorBody(502, 'rejected'))
  assert.equal(await second, false)
  assert.equal(busyStore.get(ENTITY), undefined, 'failure of the last one ends the marker at once')
})

test('a stop goes out at once beside a running open_cover, with the right body, and drops the queued intent', async () => {
  setup('open')
  const COVER = 'demo/cover.shutter'
  const waiting = manualReplies()
  const open = call(COVER, 'open_cover')
  const queued = call(COVER, 'close_cover')
  const stop = call(COVER, 'stop_cover')
  await tick()
  assert.equal(await queued, false, 'the queued close is discarded by the stop')
  assert.deepEqual(bodies.map((b) => b.action), ['open_cover', 'stop_cover'], 'the stop was sent while open_cover is still open')
  assert.deepEqual(bodies[1], { entity: COVER, action: 'stop_cover', data: {}, confirmed: false })
  waiting[1](ok())
  assert.equal(await stop, true)
  assert.equal(busyStore.get(COVER), true, 'the first request is still open')
  waiting[0](ok())
  assert.equal(await open, true)
  assert.equal(bodies.length, 2, 'nothing else was sent')
  new EntityFeed().applyState({ [COVER]: { s: 'open', a: {} } })
})

test('every STOP_LIKE action bypasses; a plain action does not', async () => {
  for (const action of STOP_LIKE) {
    setup('open')
    const waiting = manualReplies()
    const running = call(ENTITY, 'turn_on')
    const stopper = call(ENTITY, action)
    await tick()
    assert.deepEqual(bodies.map((b) => b.action), ['turn_on', action], action)
    reply = ok
    waiting.forEach((settle) => settle(ok()))
    await Promise.all([running, stopper])
    new EntityFeed().applyState({ [ENTITY]: { s: 'on', a: {} } })
  }
  assert.deepEqual([...STOP_LIKE].sort(), ['media_pause', 'media_stop', 'pause', 'return_to_base', 'stop', 'stop_cover', 'stop_cover_tilt', 'turn_off'])
})

test('a first request that fails for a normal reason does not stop the queued intent', async () => {
  setup('open')
  const waiting = manualReplies()
  const first = call(ENTITY, 'turn_on', { brightness_pct: 10 })
  const second = call(ENTITY, 'turn_on', { brightness_pct: 50 })
  await tick()
  reply = ok
  waiting[0](errorBody(502, 'rejected'))
  assert.equal(await first, false)
  assert.equal(await second, true)
  assert.deepEqual(bodies.map((b) => b.data), [{ brightness_pct: 10 }, { brightness_pct: 50 }])
})

test('not_connected / network on the first request drops the queued intent, one toast', async () => {
  for (const settle of [(w: { (r: Response): void; fail: (e: unknown) => void }) => w(errorBody(503, 'not_connected')), (w: { fail: (e: unknown) => void }) => w.fail(new TypeError('failed to fetch'))]) {
    setup('open')
    const waiting = manualReplies()
    const first = call(ENTITY, 'turn_on')
    const second = call(ENTITY, 'turn_on', { brightness_pct: 50 })
    await tick()
    reply = ok
    settle(waiting[0])
    assert.equal(await first, false)
    assert.equal(await second, false)
    assert.equal(bodies.length, 1, 'the queued intent was not sent')
    assert.equal(busyStore.get(ENTITY), undefined)
    assert.ok(kvToast())
  }
})

test('an entity with confirm is never queued: a second tap toasts "busy" and resolves false', async () => {
  setup('open')
  setSession({ dashboardId: 'd', view: 'v', rules: new Map([[ENTITY, { controllable: true, readonly: false, confirm: true, actions: null }]]) })
  const waiting = manualReplies()
  const first = call(ENTITY, 'turn_on')
  await tick() // the question is on screen
  assert.equal(await call(ENTITY, 'turn_on'), false)
  assert.equal(kvToast()?.key, 'dash.errors.busy')
  answerConfirm(true)
  await tick()
  waiting[0](ok())
  assert.equal(await first, true)
  assert.equal(bodies.length, 1)
  new EntityFeed().applyState({ [ENTITY]: { s: 'on', a: {} } })
})

test('confirmed: true is sent only after the dialog was answered yes, never by default', async () => {
  // plain action: confirmed is false
  setup('open')
  assert.equal(await call(ENTITY, 'turn_on'), true)
  assert.equal(bodies[0].confirmed, false)
  new EntityFeed().applyState({ [ENTITY]: { s: 'on', a: {} } })

  // card says confirm: nothing is sent before the answer; yes sends confirmed: true
  setup('open')
  setSession({ dashboardId: 'd', view: 'v', rules: new Map([[ENTITY, { controllable: true, readonly: false, confirm: true, actions: null }]]) })
  const yes = call(ENTITY, 'turn_on')
  await tick()
  assert.equal(bodies.length, 0, 'no request before the dialog is answered')
  answerConfirm(true)
  assert.equal(await yes, true)
  assert.equal(bodies.length, 1)
  assert.equal(bodies[0].confirmed, true)
  new EntityFeed().applyState({ [ENTITY]: { s: 'on', a: {} } })

  // no: nothing is sent at all
  setup('open')
  setSession({ dashboardId: 'd', view: 'v', rules: new Map([[ENTITY, { controllable: true, readonly: false, confirm: true, actions: null }]]) })
  const no = call(ENTITY, 'turn_on')
  await tick()
  answerConfirm(false)
  assert.equal(await no, false)
  assert.equal(bodies.length, 0)
  assert.equal(busyStore.get(ENTITY), undefined)
})

test('a 409 confirmation_required asks, and only a yes repeats the request with confirmed: true', async () => {
  setup('open')
  reply = (body) => (body.confirmed ? ok() : errorBody(409, 'confirmation_required'))
  const pending = call(ENTITY, 'turn_on')
  await tick()
  assert.deepEqual(bodies.map((b) => b.confirmed), [false])
  answerConfirm(true)
  assert.equal(await pending, true)
  assert.deepEqual(bodies.map((b) => b.confirmed), [false, true])
  new EntityFeed().applyState({ [ENTITY]: { s: 'on', a: {} } })

  setup('open')
  reply = (body) => (body.confirmed ? ok() : errorBody(409, 'confirmation_required'))
  const declined = call(ENTITY, 'turn_on')
  await tick()
  answerConfirm(false)
  assert.equal(await declined, false)
  assert.deepEqual(bodies.map((b) => b.confirmed), [false], 'never confirmed without a yes')
})
