import test from 'node:test'
import assert from 'node:assert/strict'
import { KNOWN_ERROR_CODES, errorTextKey, streamNoteKey } from '../app/ui/react/dash/errors'
import { BACKOFF_MAX_MS, BACKOFF_MIN_MS, BUSY_RETRY_MS, planAfterEnd, planAfterFailure } from '../app/ui/react/dash/stream'
import { readFileSync } from 'node:fs'

const locale = JSON.parse(readFileSync('locales/extended_dashboards.en.json', 'utf8')).dash

// rnd() = 0.5 is the middle of the jitter: the planned wait itself
const MID = () => 0.5

test('every code of docs/api.md has its own text key', () => {
  const documented = readFileSync('docs/api.md', 'utf8').match(/\b[a-z_]{4,}\b/g)!
  const wanted = [
    'invalid_body', 'too_large', 'dashboard_not_found', 'entity_not_found', 'control_forbidden', 'not_controllable', 'readonly',
    'action_not_allowed', 'action_not_declared', 'no_access', 'confirmation_required', 'bad_parameter', 'rate_limited', 'not_connected',
    'connector_unavailable', 'not_ready', 'rejected', 'bad_reply', 'timeout', 'bad_query', 'manage_required', 'feature_control_forbidden',
    'feature_not_configured', 'grant_changed', 'too_many_streams', 'stream_capacity', 'stream_not_available', 'stream_needs_user',
  ]
  for (const code of wanted) {
    assert.ok(documented.includes(code), `${code} is in docs/api.md`)
    assert.equal(errorTextKey(code), `dash.errors.${code}`)
  }
})

test('every known code has a text in the locale', () => {
  for (const code of KNOWN_ERROR_CODES) assert.ok(locale.errors[code], code)
  for (const key of ['forbidden', 'not_found', 'generic']) assert.ok(locale.errors[key], key)
})

test('unknown codes fall back by status, then to the generic text', () => {
  assert.equal(errorTextKey('something_new', 0), 'dash.errors.network')
  assert.equal(errorTextKey('something_new', 403), 'dash.errors.forbidden')
  assert.equal(errorTextKey('something_new', 404), 'dash.errors.not_found')
  assert.equal(errorTextKey('something_new', 429), 'dash.errors.rate_limited')
  assert.equal(errorTextKey(null, 500), 'dash.errors.generic')
})

test('stream notes by code', () => {
  assert.equal(streamNoteKey('stream_needs_user'), 'dash.stream.needs_user')
  assert.equal(streamNoteKey('stream_not_available'), 'dash.stream.not_available')
  assert.equal(streamNoteKey(undefined), 'dash.stream.unavailable')
  for (const key of ['not_available', 'needs_user', 'too_many', 'capacity', 'unavailable', 'lead']) assert.ok(locale.stream[key], key)
})

test('stream plans: 403s are final, 429 and 503 retry after 30 s, 409 retries at once', () => {
  assert.deepEqual(planAfterFailure({ status: 403, code: 'stream_not_available' }, 1000, 0, MID), { kind: 'unavailable', code: 'stream_not_available', retryMs: null })
  assert.deepEqual(planAfterFailure({ status: 403, code: 'stream_needs_user' }, 1000, 0, MID), { kind: 'unavailable', code: 'stream_needs_user', retryMs: null })
  assert.deepEqual(planAfterFailure({ status: 429, code: 'too_many_streams' }, 1000, 0, MID), { kind: 'unavailable', code: 'too_many_streams', retryMs: BUSY_RETRY_MS })
  assert.deepEqual(planAfterFailure({ status: 503, code: 'stream_capacity' }, 1000, 0, MID), { kind: 'unavailable', code: 'stream_capacity', retryMs: BUSY_RETRY_MS })
  assert.deepEqual(planAfterFailure({ status: 409, code: 'grant_changed' }, 4000, 1, MID), { kind: 'retry', delayMs: 0, refresh: true, backoff: 4000 })
})

test('a stuck grant_changed does not spin: after three in a row it backs off', () => {
  const plan = planAfterFailure({ status: 409, code: 'grant_changed' }, 1000, 3, MID)
  assert.equal(plan.kind === 'retry' && plan.delayMs, 1000)
})

test('backoff doubles from 1 s up to 30 s', () => {
  let backoff = BACKOFF_MIN_MS
  const waits: number[] = []
  for (let i = 0; i < 8; i++) {
    const plan = planAfterFailure({ status: 0, code: 'network' }, backoff, 0, MID)
    assert.equal(plan.kind, 'retry')
    if (plan.kind === 'retry') {
      waits.push(plan.delayMs)
      backoff = plan.backoff
    }
  }
  assert.deepEqual(waits, [1000, 2000, 4000, 8000, 16000, 30000, 30000, 30000])
  assert.equal(BACKOFF_MAX_MS, 30000)
  assert.deepEqual(planAfterEnd(1000, MID), { kind: 'retry', delayMs: 1000, refresh: true, backoff: 2000 })
})
