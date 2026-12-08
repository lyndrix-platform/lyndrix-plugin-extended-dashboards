// Retry planning, pure. The random source is a parameter so tests can pin it.
//
// Why jitter: after a longer outage every wall tablet notices at the same
// moment; without it they all ask again in step. Each wait is spread by
// +/- `JITTER` around the planned value; the planned value (the "base") grows
// without jitter so the schedule stays predictable.

export type Random = () => number

export interface Schedule {
  /** first wait */
  minMs: number
  /** the wait never grows beyond this */
  maxMs: number
}

/** Spread of every wait: +/- 25 %. */
export const JITTER = 0.25

/** `ms` spread by +/- `spread` (`rnd()` in [0, 1)). */
export const jittered = (ms: number, rnd: Random = Math.random, spread = JITTER): number =>
  Math.max(0, Math.round(ms * (1 - spread + 2 * spread * rnd())))

/** The base wait after `base` (doubling, capped). */
export const grow = (base: number, schedule: Schedule): number => Math.min(base * 2, schedule.maxMs)

/** Stream reconnects: 1 s … 30 s. */
export const STREAM_SCHEDULE: Schedule = { minMs: 1000, maxMs: 30_000 }
/** Document and catalog, transient trouble (network, 5xx, 503 `not_ready`): 5 s … 60 s. */
export const TRANSIENT_SCHEDULE: Schedule = { minMs: 5000, maxMs: 60_000 }
/** Document and catalog, the server said no (403, 404, 429, …): 30 s … 5 min. */
export const REFUSED_SCHEDULE: Schedule = { minMs: 30_000, maxMs: 300_000 }
/** A connection that stayed open this long counts as a success: the stream's backoff starts over. */
export const STABLE_MS = 30_000
/** A `Retry-After` longer than this is not believed. */
export const RETRY_AFTER_CAP_MS = 10 * 60_000

/** `Retry-After` (delta-seconds or an HTTP date) in ms, or null when absent or unusable. */
export function parseRetryAfter(value: string | null | undefined, nowMs: number = Date.now()): number | null {
  if (!value) return null
  const text = value.trim()
  let ms: number
  if (/^\d+$/.test(text)) ms = Number(text) * 1000
  else {
    const at = Date.parse(text)
    if (!Number.isFinite(at)) return null
    ms = at - nowMs
  }
  return Math.min(Math.max(ms, 0), RETRY_AFTER_CAP_MS)
}

export interface Failure {
  /** HTTP status, 0 when no answer came */
  status: number
  code?: string
  retryAfterMs?: number | null
}

/** An error that goes away by itself: no answer, a timeout, or the server is unwell (5xx, `not_ready`). */
export const isTransient = (failure: Failure): boolean => failure.status === 0 || failure.status === 408 || failure.status >= 500

export interface RetryPlan {
  /** wait before the next try (jittered, honours `Retry-After`) */
  delayMs: number
  /** the planned base wait of this failure; feed the next call with `attempt + 1` */
  baseMs: number
}

/**
 * When to read a document (or the catalog) again after failure number
 * `attempt` (0 = the first). Null: do not retry on a timer (a refused read
 * outside a kiosk with a hidden tab; the caller waits for the tab to show).
 */
export function planDocumentRetry(failure: Failure, attempt: number, persistent: boolean, rnd: Random = Math.random): RetryPlan | null {
  const transient = isTransient(failure)
  if (!transient && !persistent) return null
  const schedule = transient ? TRANSIENT_SCHEDULE : REFUSED_SCHEDULE
  const baseMs = Math.min(schedule.minMs * 2 ** Math.max(0, attempt), schedule.maxMs)
  const delayMs = Math.max(jittered(baseMs, rnd), failure.retryAfterMs ?? 0)
  return { delayMs, baseMs }
}

/** Does a retry on a timer make sense right now? A kiosk always; otherwise only while the tab is visible. */
export const persistentRetry = (kiosk: boolean): boolean =>
  kiosk || typeof document === 'undefined' || document.visibilityState === 'visible'

/** "30 s", "4 min": the wait as the error page shows it, rounded to 10 s below a minute. */
export function formatWait(ms: number): string {
  const s = Math.max(0, Math.round(ms / 1000))
  const tens = Math.max(10, Math.round(s / 10) * 10)
  return tens < 60 ? `${tens} s` : `${Math.max(1, Math.round(s / 60))} min`
}
