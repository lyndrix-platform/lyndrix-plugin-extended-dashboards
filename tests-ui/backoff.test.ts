import test from 'node:test'
import assert from 'node:assert/strict'
import {
  JITTER, REFUSED_SCHEDULE, RETRY_AFTER_CAP_MS, TRANSIENT_SCHEDULE, formatWait, isTransient, jittered, parseRetryAfter, planDocumentRetry,
} from '../app/ui/react/dash/backoff'
import { BUSY_RETRY_MS, planAfterEnd, planAfterFailure } from '../app/ui/react/dash/stream'

const MID = () => 0.5

test('jitter stays within +/- 25 % and is exact at the middle', () => {
  assert.equal(jittered(1000, MID), 1000)
  assert.equal(jittered(1000, () => 0), 750)
  assert.equal(jittered(1000, () => 0.999999), 1250)
  assert.equal(JITTER, 0.25)
  for (let i = 0; i < 200; i++) {
    const ms = jittered(8000)
    assert.ok(ms >= 6000 && ms <= 10000, String(ms))
  }
})

test('stream plans are spread: two tablets with different luck do not wait the same', () => {
  const a = planAfterEnd(4000, () => 0.1)
  const b = planAfterEnd(4000, () => 0.9)
  assert.equal(a.kind === 'retry' && a.delayMs, 3200)
  assert.equal(b.kind === 'retry' && b.delayMs, 4800)
  assert.equal(a.kind === 'retry' && a.backoff, 8000)
})

test('a busy stream waits 30 s (spread) and never less than Retry-After', () => {
  const plan = planAfterFailure({ status: 429, code: 'too_many_streams', retryAfterMs: 120_000 }, 1000, 0, MID)
  assert.deepEqual(plan, { kind: 'unavailable', code: 'too_many_streams', retryMs: 120_000 })
  const low = planAfterFailure({ status: 429, code: 'too_many_streams' }, 1000, 0, () => 0)
  assert.equal(low.kind === 'unavailable' && low.retryMs, BUSY_RETRY_MS * 0.75)
})

test('document retry: transient errors 5 s growing to 60 s', () => {
  const waits = [0, 1, 2, 3, 4, 5, 6].map((n) => planDocumentRetry({ status: 0 }, n, true, MID)!.delayMs)
  assert.deepEqual(waits, [5000, 10_000, 20_000, 40_000, 60_000, 60_000, 60_000])
  assert.equal(TRANSIENT_SCHEDULE.maxMs, 60_000)
  for (const status of [500, 502, 503]) assert.ok(isTransient({ status }), String(status))
  assert.ok(!isTransient({ status: 404 }) && !isTransient({ status: 403 }) && !isTransient({ status: 429 }))
})

test('document retry: refused reads 30 s growing to 5 min, in a kiosk or a visible tab only', () => {
  const waits = [0, 1, 2, 3, 4, 5].map((n) => planDocumentRetry({ status: 404, code: 'dashboard_not_found' }, n, true, MID)!.delayMs)
  assert.deepEqual(waits, [30_000, 60_000, 120_000, 240_000, 300_000, 300_000])
  assert.equal(REFUSED_SCHEDULE.maxMs, 300_000)
  assert.equal(planDocumentRetry({ status: 403 }, 0, false, MID), null)
  // trouble on the server side retries whatever the tab does
  assert.ok(planDocumentRetry({ status: 503, code: 'not_ready' }, 0, false, MID))
})

test('document retry honours Retry-After as a lower bound', () => {
  assert.equal(planDocumentRetry({ status: 429, retryAfterMs: 90_000 }, 0, true, MID)!.delayMs, 90_000)
  assert.equal(planDocumentRetry({ status: 429, retryAfterMs: 1000 }, 0, true, MID)!.delayMs, 30_000)
})

test('document retry spreads its waits', () => {
  assert.equal(planDocumentRetry({ status: 0 }, 0, true, () => 0)!.delayMs, 3750)
  assert.equal(planDocumentRetry({ status: 0 }, 0, true, () => 0.999999)!.delayMs, 6250)
})

test('Retry-After: seconds, a date, garbage, and the cap', () => {
  assert.equal(parseRetryAfter('120'), 120_000)
  assert.equal(parseRetryAfter('0'), 0)
  assert.equal(parseRetryAfter(null), null)
  assert.equal(parseRetryAfter('soon'), null)
  assert.equal(parseRetryAfter('Wed, 21 Oct 2026 07:28:30 GMT', Date.parse('Wed, 21 Oct 2026 07:28:00 GMT')), 30_000)
  assert.equal(parseRetryAfter('Wed, 21 Oct 2026 07:28:00 GMT', Date.parse('Wed, 21 Oct 2026 07:29:00 GMT')), 0)
  assert.equal(parseRetryAfter('999999'), RETRY_AFTER_CAP_MS)
})

test('the wait is shown in 10 s steps, then minutes', () => {
  assert.equal(formatWait(31_400), '30 s')
  assert.equal(formatWait(4000), '10 s')
  assert.equal(formatWait(59_000), '1 min')
  assert.equal(formatWait(240_000), '4 min')
})
