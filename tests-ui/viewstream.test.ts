// ViewStream driven by an injected ticket/connect source and a fake clock:
// no network, no real timers.
import test from 'node:test'
import assert from 'node:assert/strict'
import { STALE_LIMIT_MS, SILENCE_MS, ViewStream } from '../app/ui/react/dash/stream'
import { entityStore, connectorsStore, linkStore } from '../app/ui/react/dash/store'

// ─── fake clock ───────────────────────────────────────────────────────────────

interface Timer { id: number; due: number; fn: () => void; every: number | null }
const real = { setTimeout: globalThis.setTimeout, clearTimeout: globalThis.clearTimeout, setInterval: globalThis.setInterval, clearInterval: globalThis.clearInterval, now: Date.now }

function installClock() {
  let now = 1_000_000
  let next = 1
  const timers = new Map<number, Timer>()
  const g = globalThis as Record<string, unknown>
  const add = (fn: () => void, ms: number, every: number | null) => {
    const id = next++
    timers.set(id, { id, due: now + Math.max(0, ms ?? 0), fn, every })
    return id
  }
  g.setTimeout = (fn: () => void, ms: number) => add(fn, ms, null)
  g.setInterval = (fn: () => void, ms: number) => add(fn, ms, ms)
  g.clearTimeout = g.clearInterval = (id: number) => void timers.delete(id)
  Date.now = () => now
  const flush = async () => {
    for (let i = 0; i < 4; i++) await new Promise<void>((resolve) => real.setTimeout.call(globalThis, resolve, 0))
  }
  return {
    pending: () => timers.size,
    flush,
    /** Run every timer due within `ms`, in order, letting promises settle after each. */
    async advance(ms: number) {
      const target = now + ms
      await flush()
      for (;;) {
        const due = [...timers.values()].filter((t) => t.due <= target).sort((a, b) => a.due - b.due || a.id - b.id)[0]
        if (!due) break
        now = due.due
        if (due.every !== null) due.due += due.every
        else timers.delete(due.id)
        due.fn()
        await flush()
      }
      now = target
      await flush()
    },
    restore() {
      Object.assign(globalThis, { setTimeout: real.setTimeout, clearTimeout: real.clearTimeout, setInterval: real.setInterval, clearInterval: real.clearInterval })
      Date.now = real.now
    },
  }
}

// ─── fake connections ─────────────────────────────────────────────────────────

const frame = (event: string, data: unknown) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`
const SNAPSHOT = frame('snapshot', { dashboard: 'd', view: 'main', etag: 'e', states: { 'demo/light.a': { s: 'on' }, 'demo/binary_sensor.smoke': { s: 'on' } }, connectors: [{ connector: 'demo', access: 'ok', phase: 'connected' }] })

interface Conn { response: Response; push(text: string): void; close(): void }
function openConnection(signal: AbortSignal): Conn {
  let ctrl!: ReadableStreamDefaultController<Uint8Array>
  const body = new ReadableStream<Uint8Array>({ start: (c) => { ctrl = c } })
  const enc = new TextEncoder()
  signal.addEventListener('abort', () => { try { ctrl.error(new Error('aborted')) } catch { /* closed */ } })
  return {
    response: new Response(body, { status: 200 }),
    push: (text) => ctrl.enqueue(enc.encode(text)),
    close: () => ctrl.close(),
  }
}
const failure = (status: number, code: string) => new Response(JSON.stringify({ error: { code, message: code } }), { status })

type Script = (index: number, signal: AbortSignal) => Conn | Response

function rig(script: Script, random = () => 0.5) {
  const clock = installClock()
  entityStore.clear()
  connectorsStore.set([])
  linkStore.set({ phase: 'connecting' })
  const conns: Conn[] = []
  const log = { tickets: 0, connects: 0, refreshes: 0 }
  const stream = new ViewStream({
    dashboardId: 'd',
    view: 'main',
    random,
    refreshDocument: async () => { log.refreshes += 1 },
    openTicket: async () => `T${++log.tickets}`,
    connect: async (_ticket, signal) => {
      const out = script(log.connects++, signal)
      if (out instanceof Response) return out
      conns.push(out)
      return out.response
    },
  })
  return { clock, stream, conns, log }
}

const smoke = () => entityStore.get('demo/binary_sensor.smoke')?.s

test('open, snapshot, state, server closes, jittered backoff, reopen', async () => {
  const { clock, stream, conns, log } = rig((_i, signal) => openConnection(signal), () => 0)
  try {
    stream.start()
    await clock.flush()
    assert.equal(log.connects, 1)
    assert.equal(linkStore.get().phase, 'connecting')
    conns[0].push(SNAPSHOT)
    await clock.flush()
    assert.equal(linkStore.get().phase, 'open')
    assert.equal(entityStore.get('demo/light.a')?.s, 'on')
    conns[0].push(frame('state', { 'demo/light.a': { s: 'off' } }))
    await clock.flush()
    assert.equal(entityStore.get('demo/light.a')?.s, 'off')

    conns[0].close()
    await clock.flush()
    assert.equal(linkStore.get().phase, 'retrying')
    // random() = 0 is the low end of the spread: 1 s * 0.75
    await clock.advance(749)
    assert.equal(log.connects, 1)
    await clock.advance(1)
    assert.equal(log.connects, 2)
    assert.equal(log.refreshes, 1, 'the document is read again before the new ticket')
    assert.equal(log.tickets, 2)
  } finally {
    stream.stop()
    clock.restore()
  }
})

test('the wait grows between short connections and starts over after a connection that lasted', async () => {
  const { clock, stream, conns, log } = rig((_i, signal) => openConnection(signal))
  try {
    stream.start()
    await clock.flush()
    // two short connections: 1 s, then 2 s
    conns[0].push(SNAPSHOT); await clock.flush(); conns[0].close(); await clock.flush()
    await clock.advance(1000)
    assert.equal(log.connects, 2)
    conns[1].push(SNAPSHOT); await clock.flush(); conns[1].close(); await clock.flush()
    await clock.advance(1999)
    assert.equal(log.connects, 2)
    await clock.advance(1)
    assert.equal(log.connects, 3)
    // a connection that stayed open 31 s: the next wait is 1 s again
    conns[2].push(SNAPSHOT); await clock.flush()
    await clock.advance(31_000)
    conns[2].push(frame('ping', { now: 1 })); conns[2].close(); await clock.flush()
    await clock.advance(1000)
    assert.equal(log.connects, 4)
  } finally {
    stream.stop()
    clock.restore()
  }
})

test('watchdog: 50 s without any event closes the connection and reconnects', async () => {
  const { clock, stream, conns, log } = rig((_i, signal) => openConnection(signal))
  try {
    stream.start()
    await clock.flush()
    conns[0].push(SNAPSHOT)
    await clock.flush()
    await clock.advance(SILENCE_MS - 1000)
    assert.equal(linkStore.get().phase, 'open')
    conns[0].push(frame('ping', { now: 1 }))
    await clock.advance(SILENCE_MS - 1000)
    assert.equal(linkStore.get().phase, 'open', 'a ping resets the silence')
    await clock.advance(20_000)
    assert.equal(linkStore.get().phase, 'retrying')
    await clock.advance(1000)
    assert.equal(log.connects, 2)
  } finally {
    stream.stop()
    clock.restore()
  }
})

test('too_many_streams keeps the values stale, retries after 30 s, drops them after the stale limit', async () => {
  const { clock, stream, conns, log } = rig((i, signal) => (i === 0 ? openConnection(signal) : failure(429, 'too_many_streams')))
  try {
    stream.start()
    await clock.flush()
    conns[0].push(SNAPSHOT)
    await clock.flush()
    conns[0].close()
    await clock.advance(1000)
    assert.equal(log.connects, 2)
    assert.deepEqual(linkStore.get(), { phase: 'unavailable', code: 'too_many_streams' })
    assert.equal(smoke(), 'on', 'a running alarm stays on the wall')
    assert.equal(entityStore.get('demo/light.a')?.s, 'on')
    assert.equal(connectorsStore.get().length, 1)
    await clock.advance(29_999)
    assert.equal(log.connects, 2)
    await clock.advance(1)
    assert.equal(log.connects, 3)
    assert.equal(smoke(), 'on')
    await clock.advance(STALE_LIMIT_MS)
    assert.equal(smoke(), undefined, 'older than the limit: gone')
    assert.equal(connectorsStore.get().length, 0)
    assert.equal(linkStore.get().phase, 'unavailable', 'and it keeps trying')
  } finally {
    stream.stop()
    clock.restore()
  }
})

test('a network failure keeps the values stale too, and a new snapshot ends the stale limit', async () => {
  const { clock, stream, conns } = rig((i, signal) => (i === 1 ? failure(500, 'oops') : openConnection(signal)))
  try {
    stream.start()
    await clock.flush()
    conns[0].push(SNAPSHOT)
    await clock.flush()
    conns[0].close()
    await clock.advance(1000)
    assert.equal(linkStore.get().phase, 'retrying')
    assert.equal(smoke(), 'on')
    await clock.advance(2000)
    conns[1].push(SNAPSHOT)
    await clock.flush()
    assert.equal(linkStore.get().phase, 'open')
    // pings keep the link alive for longer than the limit; the limit armed by the loss must not fire
    for (let t = 0; t < STALE_LIMIT_MS * 2; t += 15_000) {
      conns[1].push(frame('ping', { now: t }))
      await clock.advance(15_000)
    }
    assert.equal(smoke(), 'on', 'the limit was cancelled by the snapshot')
  } finally {
    stream.stop()
    clock.restore()
  }
})

test('grant_changed as an HTTP answer: values go at once, third in a row backs off', async () => {
  const { clock, stream, conns, log } = rig((i, signal) => (i === 0 ? openConnection(signal) : failure(409, 'grant_changed')))
  try {
    stream.start()
    await clock.flush()
    conns[0].push(SNAPSHOT)
    await clock.flush()
    conns[0].close()
    await clock.advance(1000)
    // conflicts 1 and 2 retry without a wait, number 3 waits
    assert.equal(log.connects, 4)
    assert.equal(smoke(), undefined)
    await clock.advance(1999)
    assert.equal(log.connects, 4)
    await clock.advance(1)
    assert.equal(log.connects, 5)
  } finally {
    stream.stop()
    clock.restore()
  }
})

test('grant_changed as an error event goes through the same planner and backs off', async () => {
  const { clock, stream, log } = rig((_i, signal) => {
    const conn = openConnection(signal)
    conn.push(frame('error', { code: 'grant_changed' }))
    return conn
  })
  try {
    stream.start()
    await clock.flush()
    assert.equal(log.connects, 3, 'two immediate retries, then the planner waits')
    await clock.advance(999)
    assert.equal(log.connects, 3)
    await clock.advance(1)
    assert.equal(log.connects, 4)
    await clock.advance(1999)
    assert.equal(log.connects, 4)
    await clock.advance(1)
    assert.equal(log.connects, 5)
  } finally {
    stream.stop()
    clock.restore()
  }
})

test('a reload event reads the document again before reconnecting; access_changed drops the values', async () => {
  for (const [reason, kept] of [['dashboard_changed', true], ['stopping', true], ['access_changed', false]] as const) {
    const { clock, stream, conns, log } = rig((_i, signal) => openConnection(signal))
    try {
      stream.start()
      await clock.flush()
      conns[0].push(SNAPSHOT)
      await clock.flush()
      conns[0].push(frame('reload', { reason }))
      await clock.flush()
      assert.equal(linkStore.get().phase, 'retrying', reason)
      assert.equal(smoke(), kept ? 'on' : undefined, reason)
      assert.equal(log.refreshes, 0)
      await clock.advance(1000)
      assert.equal(log.refreshes, 1, reason)
      assert.equal(log.connects, 2, reason)
    } finally {
      stream.stop()
      clock.restore()
    }
  }
})

test('final codes drop the values and stop retrying', async () => {
  const { clock, stream, conns, log } = rig((i, signal) => (i === 0 ? openConnection(signal) : failure(403, 'stream_not_available')))
  try {
    stream.start()
    await clock.flush()
    conns[0].push(SNAPSHOT)
    await clock.flush()
    conns[0].close()
    await clock.advance(1000)
    assert.equal(linkStore.get().phase, 'unavailable')
    assert.equal(smoke(), undefined)
    await clock.advance(10 * 60_000)
    assert.equal(log.connects, 2)
    assert.equal(clock.pending(), 1, 'only the watchdog interval is left')
  } finally {
    stream.stop()
    clock.restore()
  }
})

test('stop() during a pending retry leaves no timer behind and removes the values', async () => {
  const { clock, stream, conns, log } = rig((_i, signal) => openConnection(signal))
  try {
    stream.start()
    await clock.flush()
    conns[0].push(SNAPSHOT)
    await clock.flush()
    conns[0].close()
    await clock.flush()
    assert.equal(linkStore.get().phase, 'retrying')
    assert.ok(clock.pending() >= 3, 'watchdog, retry wait and stale limit')
    stream.stop()
    await clock.flush()
    assert.equal(clock.pending(), 0)
    assert.equal(smoke(), undefined)
    await clock.advance(10 * 60_000)
    assert.equal(log.connects, 1)
  } finally {
    stream.stop()
    clock.restore()
  }
})
