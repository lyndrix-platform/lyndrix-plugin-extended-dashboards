// The `pin` card as the page runs it: the real card, the real Jarvis client and
// socket bridge, against a fake socket, a fake REST and a stand-in for the
// shell's PinDialog.
import { FakeSocket, rest } from './pinDom'
import type { Answer } from './pinDom'
import { afterEach, beforeEach, mock, test } from 'node:test'
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import * as React from 'react'
import { createRoot, type Root } from 'react-dom/client'
import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'
import { ARM_MS, pin } from '../app/ui/react/dash/cards/pin'
import { pinStore, resetPin } from '../app/ui/react/dash/cards/pin/controller'
import { DashboardContext } from '../app/ui/react/dash/context'
import { Night } from '../app/ui/react/dash/features/night/Night'
import type { DashboardApi } from '../app/ui/react/dash/contract'
import { elevation, MAX_APPROVAL_TEXT, MAX_TRANSCRIPT, TALK_START_MS } from '../app/ui/react/lib/elevation'

const { act, createElement } = React

const en = JSON.parse(readFileSync('locales/extended_dashboards.en.json', 'utf8'))
i18n.use(initReactI18next).init({ lng: 'en', resources: { en: { extended_dashboards: en } } })

const PIN = '271828'
const GRANT = 'grant-header.grant-signature'

interface DialogProps {
  onSubmit: (pin: string) => void
  onClose: () => void
  error: string | null
  lockedUntil: number | null
  busy: boolean
}
let dialog: DialogProps | null = null
function FakeDialog(props: DialogProps) {
  dialog = props
  React.useEffect(() => () => void (dialog = null), [])
  return createElement('div', { 'data-testid': 'dialog' })
}
const shell = (withDialog: boolean) => {
  ;(window as unknown as Record<string, unknown>).__lyndrix_ui = withDialog ? { PinDialog: FakeDialog } : { toast: {} }
}

const NOW = 1_700_000_000_000
const START_VIEW = elevation.view.get()
let root: Root | null = null
let host: HTMLElement
let logged: string[]
const consoleMethods = ['log', 'info', 'warn', 'error', 'debug'] as const
const originals = consoleMethods.map((m) => console[m])

const status = (over: Record<string, unknown> = {}): Answer => [200, { enabled: true, configured: true, locked_until: null, active: null, ...over }]

beforeEach(() => {
  mock.timers.enable({ apis: ['setTimeout', 'setInterval', 'Date'], now: NOW })
  logged = []
  consoleMethods.forEach((m) => (console[m] = (...args: unknown[]) => void logged.push(args.map(String).join(' '))))
  rest.calls = []
  rest.routes = new Map<string, Answer>([
    ['GET pin:/status', status()],
    ['POST pin:/approvals', [201, { approval_id: 'a1', expires_at: NOW / 1000 + 300, grant: GRANT }]],
    ['DELETE pin:/approvals/a1', [204]],
    ['POST host:/jarvis/session', [200, { configured: true, url: 'wss://voice.example/jarvis/tablet-a', token: 'jarvis-token', client: 'tablet-a', proto: 0, sample_rate: 16000 }]],
  ])
  FakeSocket.all = []
  shell(true)
  localStorage.clear()
  localStorage.setItem('lyndrix_token', 'login')
  elevation.view.set(START_VIEW)
  resetPin()
  window.history.replaceState({}, '', '/apps/x/dashboards?client=tablet-a')
})

afterEach(async () => {
  await act(async () => root?.unmount())
  root = null
  document.body.innerHTML = ''
  await flush()
  consoleMethods.forEach((m, i) => (console[m] = originals[i]))
  mock.timers.reset()
})

async function flush() {
  await act(async () => {
    for (let i = 0; i < 6; i++) await new Promise((resolve) => setImmediate(resolve))
  })
}

async function mount(readonly = false) {
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await show(readonly, 'view-1')
}
/** The layouts key their cards by view id: another key rebuilds the card. */
async function show(readonly: boolean, view: string) {
  const api = { id: 'd', title: 'D' } as unknown as DashboardApi
  const Card = pin.component!
  await act(async () =>
    root!.render(
      createElement(
        DashboardContext.Provider,
        { value: { api, canControl: !readonly, skin: 'grid', connectors: [] } },
        createElement(Card, { key: view, config: { id: 'p', type: 'pin', readonly, confirm: false }, dashboard: api, readonly }),
      ),
    ),
  )
  await flush()
}

const text = () => host.textContent ?? ''
const button = (label: string) => Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.trim() === label)
async function tap(label: string) {
  const target = button(label)
  if (!target) throw new Error(`no button "${label}" in: ${text()}`)
  assert.equal(target.disabled, false, `"${label}" is disabled`)
  await act(async () => target.click())
  await flush()
}
/** Time passes; the voice server pings meanwhile, so the client does not give the socket up as silent. */
async function tick(ms: number) {
  for (let left = ms; left > 0; left -= 15_000) {
    await act(async () => {
      if (FakeSocket.all.length && FakeSocket.last.readyState === FakeSocket.OPEN) FakeSocket.last.say({ type: 'ping' })
      mock.timers.tick(Math.min(left, 15_000))
    })
    await flush()
  }
}
async function say(message: Record<string, unknown>) {
  await act(async () => FakeSocket.last.say(message))
  await flush()
}
const socket = () => FakeSocket.last
const qidOf = (value: string) => createHash('sha256').update(value, 'utf8').digest('hex')
/** A question as the voice server sends it: bound to its text. */
const question = (taskId: string | number, value: string, over: Record<string, unknown> = {}) =>
  say({ type: 'elevated_approval', task_id: taskId, qid: qidOf(value), text: value, ...over })
const answers = () => socket().commands.filter((m) => m.type === 'decide')
const lastCommand = () => socket().commands[socket().commands.length - 1]

/** Card up, voice socket open, nonce received. */
async function ready(nonce = 'nonce-1') {
  await mount()
  await act(async () => socket().open())
  await say({ type: 'session', nonce })
}
async function enterPin() {
  await tap('Unlock with PIN')
  await act(async () => dialog!.onSubmit(PIN))
  await flush()
}
async function unlocked() {
  await ready()
  await enterPin()
  await say({ type: 'elevated', until: NOW / 1000 + 300 })
}

test('an older shell without PinDialog says so and starts nothing', async () => {
  shell(false)
  await mount()
  assert.match(text(), /too old for the PIN card/)
  assert.equal(rest.calls.length, 0)
  assert.equal(FakeSocket.all.length, 0)
})

test('a tablet without an id says so', async () => {
  window.history.replaceState({}, '', '/apps/x/dashboards')
  await mount()
  assert.match(text(), /tablet has no id/i)
  assert.equal(rest.calls.length, 0)
})

for (const [name, answer, expected] of [
  ['not configured', status({ configured: false }), /not configured/],
  ['switched off', status({ enabled: false }), /switched off/],
  ['503 not_configured', [503, { error: 'not_configured' }], /not configured/],
  ['plugin missing', [404, { detail: 'Not Found' }], /not installed or not active/],
  ['no permission', [403, { detail: 'missing permission' }], /may not use/],
  ['plugin warming up', [503, { detail: 'starting' }], /not available right now/],
  ['offline', 'offline', /No connection to the server/],
] as [string, Answer, RegExp][]) {
  test(`status "${name}": the card explains and the microphone stays off`, async () => {
    rest.routes.set('GET pin:/status', answer)
    await mount()
    assert.match(text(), expected)
    assert.equal(button('Unlock with PIN'), undefined)
    assert.equal(FakeSocket.all.length, 0)
  })
}

test('a voice server that never sends `session` gives a clear state', async () => {
  await mount()
  await act(async () => socket().open())
  assert.match(text(), /Waiting for the voice server/)
  await tick(5000)
  assert.match(text(), /does not support this yet/)
  assert.equal(button('Unlock with PIN'), undefined)
  assert.deepEqual(socket().commands, [])
})

test('unlock, talk, send, discard, answer a question and lock', async () => {
  await ready()
  assert.equal(rest.to('POST', 'pin:/approvals').length, 0)
  await enterPin()
  assert.deepEqual(rest.to('POST', 'pin:/approvals')[0].body, { client: 'tablet-a', nonce: 'nonce-1', pin: PIN })
  assert.deepEqual(socket().commands, [{ type: 'elevate', grant: GRANT }])
  assert.equal(dialog, null)
  assert.match(text(), /waiting for the voice server/)

  await say({ type: 'elevated', until: NOW / 1000 + 300 })
  assert.match(text(), /Unlocked/)
  assert.equal(host.querySelector('[role="timer"]')?.textContent, '05:00')
  await tick(60_000)
  assert.equal(host.querySelector('[role="timer"]')?.textContent, '04:00')

  await tap('Tap to talk')
  assert.deepEqual(lastCommand(), { type: 'talk' })
  assert.equal(button('Listening …')?.disabled, true)
  await say({ type: 'elevated_transcript', id: 7, text: 'restart the printer' })
  assert.match(text(), /restart the printer/)
  assert.equal(button('Tap to talk'), undefined)
  await tick(10_000)
  assert.equal(socket().commands.filter((m) => m.type === 'send').length, 0, 'never sent on its own')
  await tap('Send')
  assert.deepEqual(lastCommand(), { type: 'send', id: 7 })
  assert.doesNotMatch(text(), /restart the printer/)

  await tap('Tap to talk')
  await say({ type: 'elevated_transcript', id: 8, text: 'something else' })
  await tap('Discard')
  assert.deepEqual(lastCommand(), { type: 'cancel', id: 8 })

  await question('t1', 'Run the update?')
  await question('t2', 'Delete the folder?')
  assert.match(text(), /Run the update\?/)
  assert.match(text(), /1 more waiting/)
  assert.doesNotMatch(text(), /Delete the folder/)
  assert.equal(button('Allow')?.disabled, true)
  assert.equal(button('Deny')?.disabled, true)
  await tick(ARM_MS)
  assert.equal(socket().commands.filter((m) => m.type === 'decide').length, 0, 'never decided on its own')
  await tap('Allow')
  assert.deepEqual(lastCommand(), { type: 'decide', task_id: 't1', qid: qidOf('Run the update?'), decision: 'approve' })
  // The next question starts disarmed: a double tap cannot answer it.
  assert.match(text(), /Delete the folder\?/)
  assert.equal(button('Allow')?.disabled, true)
  await tick(ARM_MS)
  await tap('Deny')
  assert.deepEqual(lastCommand(), { type: 'decide', task_id: 't2', qid: qidOf('Delete the folder?'), decision: 'deny' })

  await tap('Lock now')
  assert.deepEqual(lastCommand(), { type: 'lock' })
  assert.equal(rest.to('DELETE', 'pin:/approvals/a1').length, 1)
  assert.match(text(), /Locked again/)
  assert.ok(button('Unlock with PIN'))
})

test('PIN and grant are neither stored nor logged', async () => {
  await unlocked()
  const stored = Object.keys(localStorage).map((k) => `${k}=${localStorage.getItem(k)}`).join('\n')
  const state = JSON.stringify([elevation.view.get(), pinStore.get()])
  for (const secret of [PIN, GRANT]) {
    assert.ok(!stored.includes(secret))
    assert.ok(!logged.join('\n').includes(secret))
    assert.ok(!state.includes(secret))
    assert.ok(!document.body.innerHTML.includes(secret))
  }
})

test('a question too long to show can only be denied', async () => {
  await unlocked()
  await question(3, 'x'.repeat(MAX_APPROVAL_TEXT + 1))
  await tick(ARM_MS)
  assert.equal(button('Allow')?.disabled, true)
  await act(async () => elevation.decide(elevation.view.get().approvals[0], 'approve'))
  assert.equal(socket().commands.filter((m) => m.type === 'decide').length, 0)
  await tap('Deny')
})

for (const [name, answer, expected] of [
  ['wrong PIN', [401, { error: 'wrong_pin' }], 'Wrong PIN.'],
  ['wrong PIN, wrapped by the framework', [401, { detail: { error: 'wrong_pin' } }], 'Wrong PIN.'],
  ['client not allowed', [403, { error: 'client_not_allowed' }], 'This tablet is not allowed to unlock.'],
  ['missing permission', [403, { detail: 'missing permission' }], 'This account may not use the PIN approval.'],
  ['not configured', [503, { error: 'not_configured' }], 'PIN approval is not configured.'],
  ['disabled', [503, { error: 'disabled' }], 'PIN approval is switched off.'],
  ['validation error', [422, { detail: [] }], 'The request failed.'],
  ['server error', [500], 'The request failed.'],
  ['too many requests', [429], 'Too many requests. Try again in a moment.'],
  ['offline', 'offline', 'No connection to the server.'],
  ['no grant in the answer', [201, { approval_id: 'a1' }], 'The request failed.'],
] as [string, Answer, string][]) {
  test(`PIN entry, ${name}: the dialog says so and nothing is sent`, async () => {
    rest.routes.set('POST pin:/approvals', answer)
    await ready()
    await enterPin()
    assert.equal(dialog?.error, expected)
    assert.equal(dialog?.busy, false)
    assert.deepEqual(socket().commands, [])
    assert.equal(localStorage.getItem('lyndrix_token'), 'login', 'the login stays')
  })
}

test('an expired login on the same route still signs out', async () => {
  rest.routes.set('POST pin:/approvals', [401, { detail: 'Not authenticated' }])
  await ready()
  await enterPin()
  assert.equal(localStorage.getItem('lyndrix_token'), null)
})

test('423 locks the card with a countdown and looks again afterwards', async () => {
  rest.routes.set('POST pin:/approvals', [423, { error: 'locked', retry_after: 90 }])
  await ready()
  await enterPin()
  assert.equal(dialog?.lockedUntil, NOW + 90_000)
  assert.equal(dialog?.error, 'Locked after wrong entries.')
  assert.match(text(), /01:30 left/)
  assert.equal(button('Unlock with PIN'), undefined)
  const before = rest.to('GET', 'pin:/status').length
  await tick(91_000)
  assert.ok(rest.to('GET', 'pin:/status').length > before)
  assert.ok(button('Unlock with PIN'))
})

test('a wrong PIN that locks shows the lockout of the status', async () => {
  await ready()
  rest.routes.set('POST pin:/approvals', [401, { error: 'wrong_pin' }])
  rest.routes.set('GET pin:/status', status({ locked_until: NOW / 1000 + 900 }))
  await enterPin()
  assert.match(text(), /15:00 left/)
  assert.equal(dialog?.lockedUntil, NOW + 900_000)
})

for (const [reason, expected, revoked] of [
  ['expired', /has expired/, 0],
  ['locked', /Locked again/, 1],
  ['reconnect', /was interrupted/, 1],
  ['muted', /was muted/, 1],
  ['rejected', /rejected the approval/, 1],
] as const) {
  test(`elevation_ended "${reason}" locks the card`, async () => {
    await unlocked()
    await say({ type: 'elevated_approval', task_id: 't', text: 'question' })
    await say({ type: 'elevation_ended', reason })
    assert.match(text(), expected)
    assert.doesNotMatch(text(), /question/)
    assert.equal(button('Tap to talk'), undefined)
    assert.equal(rest.to('DELETE', 'pin:/approvals/a1').length, revoked)
  })
}

test('the countdown running out locks without waiting for the server', async () => {
  await unlocked()
  await tick(300_000)
  assert.match(text(), /has expired/)
  assert.deepEqual(lastCommand(), { type: 'lock' })
})

test('a lost connection ends the approval; the new connection starts locked with a new nonce', async () => {
  await unlocked()
  await act(async () => socket().drop())
  await flush()
  assert.match(text(), /Connecting to the voice server/)
  assert.equal(rest.to('DELETE', 'pin:/approvals/a1').length, 1)
  await tick(1000)
  assert.equal(FakeSocket.all.length, 2)
  await act(async () => socket().open())
  await say({ type: 'session', nonce: 'nonce-2' })
  assert.match(text(), /was interrupted/)
  assert.deepEqual(socket().commands, [])
  assert.ok(button('Unlock with PIN'))
})

test('a grant for a connection that is gone is not sent but revoked', async () => {
  let answer!: (a: Answer) => void
  rest.routes.set('POST pin:/approvals', () => new Promise<Answer>((resolve) => (answer = resolve)))
  await ready()
  await enterPin()
  assert.equal(dialog?.busy, true)
  await say({ type: 'session', nonce: 'other' })
  await act(async () => answer([201, { approval_id: 'a1', expires_at: NOW / 1000 + 300, grant: GRANT }]))
  await flush()
  assert.deepEqual(socket().commands, [])
  assert.equal(rest.to('DELETE', 'pin:/approvals/a1').length, 1)
  assert.match(dialog?.error ?? '', /connection changed/)
})

test('no `elevated` after `elevate`: locks, revokes and says so', async () => {
  await ready()
  await enterPin()
  await tick(10_000)
  assert.deepEqual(lastCommand(), { type: 'lock' })
  assert.equal(rest.to('DELETE', 'pin:/approvals/a1').length, 1)
  assert.match(text(), /did not confirm the approval/)
})

test('an `elevated` nobody asked for is taken back', async () => {
  await ready()
  await say({ type: 'elevated', until: NOW / 1000 + 300 })
  await say({ type: 'elevated_approval', task_id: 't', text: 'question' })
  assert.deepEqual(socket().commands, [{ type: 'lock' }])
  assert.doesNotMatch(text(), /question|Time left/)
})

test('muting the microphone while unlocked locks', async () => {
  await unlocked()
  const { setJarvisMuted } = await import('../app/ui/react/lib/jarvis')
  await act(async () => setJarvisMuted(true))
  await flush()
  assert.deepEqual(lastCommand(), { type: 'lock' })
  assert.match(text(), /Microphone is off/)
  await tap(en.jarvis.unmute)
  assert.ok(button('Unlock with PIN'))
})

test('switched off while unlocked: the next status locks', async () => {
  await unlocked()
  rest.routes.set('GET pin:/status', status({ enabled: false }))
  await tick(30_000)
  assert.deepEqual(lastCommand(), { type: 'lock' })
  assert.match(text(), /switched off/)
})

test('a revocation the server does not confirm is said out loud', async () => {
  await unlocked()
  rest.routes.set('DELETE pin:/approvals/a1', [500])
  rest.routes.set('GET pin:/status', status({ active: { approval_id: 'a1', expires_at: NOW / 1000 + 300 } }))
  await tap('Lock now')
  assert.deepEqual(lastCommand(), { type: 'lock' })
  assert.match(text(), /did not confirm the revocation/)
  rest.routes.set('DELETE pin:/approvals/a1', [204])
  rest.routes.set('GET pin:/status', status())
  await tap('Revoke')
  assert.doesNotMatch(text(), /did not confirm|still active/)
})

test('an approval still active on the server can be revoked after a reload', async () => {
  rest.routes.set('GET pin:/status', status({ active: { approval_id: 'old', expires_at: NOW / 1000 + 100 } }))
  rest.routes.set('DELETE pin:/approvals/old', () => {
    rest.routes.set('GET pin:/status', status())
    return [204]
  })
  await ready()
  assert.match(text(), /still active on the server/)
  await tap('Revoke')
  assert.equal(rest.to('DELETE', 'pin:/approvals/old').length, 1)
  assert.doesNotMatch(text(), /still active/)
})

test('without the right to control the view there is no unlocking and no microphone', async () => {
  await mount(true)
  assert.match(text(), /Read only here/)
  assert.equal(button('Unlock with PIN'), undefined)
  assert.equal(FakeSocket.all.length, 0)
})

test('the question never scrolls in a box of its own, and a new one is read from the top', async () => {
  const css = readFileSync('app/ui/react/dash/cards/pin.css', 'utf8')
  const rules = [...css.matchAll(/([^{}]+)\{([^}]*)\}/g)].filter(([, selector]) => /ed-pin__(text|ask|heard)/.test(selector))
  assert.ok(rules.length >= 3)
  for (const [, selector, body] of rules) assert.doesNotMatch(body, /max-height|overflow(-y)?:|line-clamp/, selector.trim())
  // The card is held to its cell, so that it scrolls and the stage cuts nothing off.
  assert.match(css, /\.ed-bare\.ed-card--pin \{\s*flex: 1;\s*min-height: 0;/)

  await unlocked()
  const card = host.querySelector('.ed-pin') as HTMLElement
  Object.defineProperty(card, 'scrollTop', { configurable: true, writable: true, value: 240 })
  await say({ type: 'elevated_approval', task_id: 't', text: 'line' + '\n'.repeat(40) + 'end' })
  assert.equal(card.scrollTop, 0)
})

test('a sentence too long to show can only be discarded', async () => {
  await unlocked()
  await say({ type: 'elevated_transcript', id: 5, text: 'y'.repeat(MAX_TRANSCRIPT + 1) })
  assert.equal(button('Send')?.disabled, true)
  assert.match(text(), /can only be discarded/)
  await act(async () => elevation.sendTranscript(5))
  assert.equal(socket().commands.filter((m) => m.type === 'send').length, 0)
  await tap('Discard')
  assert.deepEqual(lastCommand(), { type: 'cancel', id: 5 })
})

test('no talking while the voice server speaks or thinks', async () => {
  await unlocked()
  for (const state of ['speaking', 'thinking', 'recording']) {
    await say({ type: 'state', state })
    assert.equal(button('Tap to talk')?.disabled, true, state)
  }
  await say({ type: 'state', state: 'listening' })
  assert.equal(button('Tap to talk')?.disabled, false)
})

test('a `talk` the server dropped gives the button back', async () => {
  await unlocked()
  await tap('Tap to talk')
  await tick(TALK_START_MS - 1)
  assert.ok(button('Listening …'))
  await tick(1)
  assert.equal(button('Tap to talk')?.disabled, false)

  await tap('Tap to talk')
  await say({ type: 'state', state: 'recording' })
  await tick(TALK_START_MS * 2)
  assert.equal(button('Listening …')?.disabled, true, 'a running recording is not given up')
  await say({ type: 'state', state: 'listening' })
  assert.equal(button('Tap to talk')?.disabled, false)
})

for (const via of ['approval', 'status'] as const) {
  test(`everything locked (${via}): no countdown, locked until an admin unlocks`, async () => {
    await ready()
    const locked = status({ locked_until: NOW / 1000 + 86_400, scope: 'global' })
    if (via === 'approval') {
      rest.routes.set('POST pin:/approvals', [423, { error: 'locked', retry_after: 86_400, scope: 'global' }])
      await enterPin()
    } else {
      rest.routes.set('GET pin:/status', locked)
      await tick(30_000)
    }
    assert.match(text(), /Locked until an admin unlocks it/)
    assert.doesNotMatch(text(), /\d\d:\d\d|left/)
    assert.equal(dialog, null)
    assert.equal(button('Unlock with PIN'), undefined)
    // The next status without it (an admin unlocked) offers the PIN again.
    rest.routes.set('GET pin:/status', status())
    await tick(30_000)
    assert.ok(button('Unlock with PIN'))
  })
}

test('rebuilding the card, as a view switch does, ends the approval', async () => {
  await unlocked()
  const first = socket()
  await act(async () => void (await show(false, 'view-2')))
  await flush()
  assert.equal(first.readyState, 3)
  assert.equal(elevation.view.get().until, null)
  assert.equal(rest.to('DELETE', 'pin:/approvals/a1').length, 1)
})

test('the night view waits while an approval runs', async () => {
  const screen = document.createElement('div')
  screen.className = 'ed-root ed-root--full'
  document.body.appendChild(screen)
  const night = createRoot(screen)
  const dashboard = { id: 'd', title: 'D', features: { night: { start: '00:00', end: '23:59' } }, cards: () => [] }
  await act(async () => night.render(createElement(Night, { config: {}, dashboard: dashboard as unknown as DashboardApi })))
  const covered = () => screen.querySelector('.ed-night-layer') !== null
  try {
    assert.equal(covered(), true)
    await unlocked()
    assert.equal(covered(), false)
    await say({ type: 'elevated_approval', task_id: 't', text: 'question' })
    await tick(60_000)
    assert.equal(covered(), false)
    await tap('Lock now')
    assert.equal(covered(), true)
  } finally {
    await act(async () => night.unmount())
  }
})

test('line breaks and tabs are shown as sent and do not count as hidden characters', async () => {
  const command = 'Run:\r\n\tsystemctl restart example\n\nthen wait'
  await unlocked()
  await question('t', command)
  assert.equal(host.querySelector('.ed-pin__ask .ed-pin__text')?.textContent, command.replace('\r', ''))
  await tick(ARM_MS)
  await tap('Allow')
  assert.deepEqual(lastCommand(), { type: 'decide', task_id: 't', qid: qidOf(command), decision: 'approve' })
  const css = readFileSync('app/ui/react/dash/cards/pin.css', 'utf8')
  const rule = /\.ed-pin__text \{([^}]*)\}/.exec(css)![1]
  assert.match(rule, /white-space: pre-wrap;/)
  assert.match(rule, /overflow-wrap: anywhere;/)
  const order = /\.ed-pin__ask \.ed-pin__text \{([^}]*)\}/.exec(css)![1]
  assert.match(order, /direction: ltr;/)
  assert.match(order, /unicode-bidi: bidi-override;/)
})

for (const [name, over, expected] of [
  ['without a qid', { qid: undefined }, /did not bind this question/],
  ['with a qid that is none', { qid: 'abc' }, /did not bind this question/],
  ['with a direction override', { text: 'delete\u202e all' }, /hidden or control characters/],
  ['with an invisible character', { text: 'delete\u2060 all' }, /hidden or control characters/],
  ['with a bare carriage return', { text: 'delete\rkeep all' }, /hidden or control characters/],
  ['with a line separator', { text: 'delete\u2028 all' }, /hidden or control characters/],
] as const) {
  test(`a question ${name} can only be denied`, async () => {
    await unlocked()
    await question('t', 'delete all', over)
    await tick(ARM_MS)
    assert.match(text(), expected)
    assert.equal(button('Allow')?.disabled, true)
    await act(async () => elevation.decide(elevation.view.get().approvals[0], 'approve'))
    assert.deepEqual(answers(), [])
    await tap('Deny')
    assert.equal(answers().length, 1)
    assert.equal(answers()[0].decision, 'deny')
    assert.equal('qid' in answers()[0], !('qid' in over))
  })
}

test('a new question of the same task replaces the shown one and starts disarmed', async () => {
  await unlocked()
  await question('t', 'Remove the old log?')
  await tick(ARM_MS)
  const first = elevation.view.get().approvals[0]
  // The same question once more changes nothing.
  await question('t', 'Remove the old log?')
  assert.equal(button('Allow')?.disabled, false)
  assert.doesNotMatch(text(), /has changed/)

  await question('t', 'Remove every log?')
  assert.match(text(), /Remove every log/)
  assert.doesNotMatch(text(), /Remove the old log|more waiting/)
  assert.match(text(), /The question has changed/)
  assert.equal(button('Allow')?.disabled, true)
  // A tap that was meant for the replaced question answers nothing.
  await act(async () => elevation.decide(first, 'approve'))
  assert.deepEqual(answers(), [])
  await tick(ARM_MS - 1)
  assert.equal(button('Allow')?.disabled, true)
  await tick(1)
  await tap('Allow')
  assert.deepEqual(answers(), [{ type: 'decide', task_id: 't', qid: qidOf('Remove every log?'), decision: 'approve' }])
})

test('a replacement with nothing to show takes the old question off the screen', async () => {
  await unlocked()
  await question('t', 'Remove the old log?')
  await question('t', '')
  assert.doesNotMatch(text(), /Remove the old log/)
  assert.equal(button('Allow'), undefined)
})
