// The live stream of one view: ticket → fetch-read SSE → store, and every way
// it can end.
//
//   ticket ──► GET …/stream?ticket= ──► snapshot / state / status / ping /
//                                        timers / notices ──► reload | end | error
//                    ▲                                              │
//                    └── re-read the dashboard, new ticket ◄── back off 1 s … 30 s (jittered)
//
// EventSource is not used: it hides the HTTP status of a failed connect and
// cannot tell "forbidden" from "network". fetch gives both.
import { STABLE_MS, STREAM_SCHEDULE, grow, jittered } from './backoff'
import type { Random } from './backoff'
import { API_BASE, DashApiError, dashApi, errorFromResponse } from './api'
import { STREAM_BUSY_CODES, STREAM_FINAL_CODES } from './errors'
import { noticesFeed, timersFeed } from './feeds'
import { SseParser } from './sse'
import type { SseMessage } from './sse'
import { EntityFeed, connectorsStore, linkStore, setServerNow } from './store'
import type { PingEvent, ReloadEvent, SnapshotEvent, StateEvent, StatusEvent, StreamErrorEvent } from './types'

export const BACKOFF_MIN_MS = STREAM_SCHEDULE.minMs
export const BACKOFF_MAX_MS = STREAM_SCHEDULE.maxMs
/** Pings come every 15 s; no event for this long means the link is dead. */
export const SILENCE_MS = 50_000
/** How long a 429 / 503 stream limit waits before it tries again. */
export const BUSY_RETRY_MS = 30_000
/**
 * Stale values: when the link is down (network, server restart, 429/503
 * stream limit, reload event) the last values stay on screen, dimmed by the
 * page (`ed-stale`), because a smoke alarm that disappears from the wall is
 * worse than one that is a few minutes old. They go after this long without
 * any event, or at once when the server says the rights changed
 * (`grant_changed`, `reload` with `access_changed`), when the login can never
 * stream (`stream_not_available`, `stream_needs_user`), and when the stream
 * stops (another view, another dashboard, the page closes).
 */
export const STALE_LIMIT_MS = 5 * 60_000
/** `409 grant_changed` retries at once (the document is read again first), but not forever. */
export const MAX_CONFLICTS = 3

export type Plan =
  | { kind: 'retry'; delayMs: number; refresh: boolean; backoff: number }
  | { kind: 'unavailable'; code: string; retryMs: number | null }


/**
 * What to do after the stream ended without an error (reload event, or the
 * connection just closed). The wait is `backoff` spread by +/- 25 %; the next
 * base wait doubles. `rnd` is injectable for tests.
 */
export const planAfterEnd = (backoff: number, rnd: Random = Math.random): Plan => ({
  kind: 'retry',
  delayMs: jittered(backoff, rnd),
  refresh: true,
  backoff: grow(backoff, STREAM_SCHEDULE),
})

/**
 * What to do after a failure. `backoff` is the current wait, `conflicts` how
 * many `grant_changed` answers came in a row. Pure; the loop applies it.
 */
export function planAfterFailure(
  err: { status: number; code: string; retryAfterMs?: number | null },
  backoff: number,
  conflicts: number,
  rnd: Random = Math.random,
): Plan {
  if (err.code === 'grant_changed' && conflicts < MAX_CONFLICTS) {
    // Rights changed since the ticket: re-read the document, new ticket, no wait.
    return { kind: 'retry', delayMs: 0, refresh: true, backoff }
  }
  if (STREAM_FINAL_CODES.has(err.code)) return { kind: 'unavailable', code: err.code, retryMs: null }
  if (err.code === 'unauthorized') return { kind: 'unavailable', code: err.code, retryMs: null }
  if (STREAM_BUSY_CODES.has(err.code)) {
    return { kind: 'unavailable', code: err.code, retryMs: Math.max(jittered(BUSY_RETRY_MS, rnd), err.retryAfterMs ?? 0) }
  }
  return planAfterEnd(backoff, rnd)
}

type Outcome = { kind: 'ended' } | { kind: 'reload'; reason: string | null } | { kind: 'error'; code: string }

export interface ViewStreamOptions {
  dashboardId: string
  view: string
  /** Re-read the dashboard document (rights or content may have changed). Never rejects. */
  refreshDocument: () => Promise<void>
  /** random source of the jitter (tests) */
  random?: Random
  /** get a stream ticket; default `dashApi.ticket` */
  openTicket?: (signal: AbortSignal) => Promise<string>
  /** open the stream connection; default `fetch` of the stream route */
  connect?: (ticket: string, signal: AbortSignal) => Promise<Response>
}

export class ViewStream {
  private readonly feed = new EntityFeed()
  private readonly life = new AbortController()
  private current: AbortController | null = null
  private stopped = false
  private backoff = BACKOFF_MIN_MS
  private conflicts = 0
  private lastEvent = 0
  /** when the open connection delivered its snapshot; null while none is open */
  private openedAt: number | null = null
  private reading = false
  private watchdogFired = false
  private dropTimer: ReturnType<typeof setTimeout> | undefined
  private watchdog: ReturnType<typeof setInterval> | undefined
  private wake: (() => void) | null = null

  constructor(private readonly opts: ViewStreamOptions) {}

  private get rnd(): Random {
    return this.opts.random ?? Math.random
  }

  /** A connection that stayed open long enough counts as a success: the waits start over. */
  private settle(): void {
    if (this.openedAt !== null && Date.now() - this.openedAt >= STABLE_MS) {
      this.backoff = BACKOFF_MIN_MS
      this.conflicts = 0
    }
    this.openedAt = null
  }

  start(): void {
    linkStore.set({ phase: 'connecting' })
    this.watchdog = setInterval(this.checkSilence, 10_000)
    if (typeof document !== 'undefined') document.addEventListener('visibilitychange', this.onVisible)
    void this.run()
  }

  /** Close the connection and remove what this stream showed. Safe to call twice. */
  stop(): void {
    if (this.stopped) return
    this.stopped = true
    clearInterval(this.watchdog)
    if (typeof document !== 'undefined') document.removeEventListener('visibilitychange', this.onVisible)
    this.life.abort()
    this.wake?.()
    this.dropValues()
    linkStore.set({ phase: 'connecting' })
  }

  private checkSilence = () => {
    if (this.reading && Date.now() - this.lastEvent > SILENCE_MS) {
      this.watchdogFired = true
      this.current?.abort()
    }
  }

  // A hidden tab's timers are throttled; look again when it comes back.
  private onVisible = () => {
    if (typeof document !== 'undefined' && document.visibilityState === 'visible') this.checkSilence()
  }

  private sleep(ms: number): Promise<void> {
    return new Promise((resolve) => {
      if (ms <= 0 || this.stopped) return resolve()
      const timer = setTimeout(() => {
        this.wake = null
        resolve()
      }, ms)
      this.wake = () => {
        clearTimeout(timer)
        this.wake = null
        resolve()
      }
    })
  }

  private async run(): Promise<void> {
    const { dashboardId, view, refreshDocument } = this.opts
    while (!this.stopped) {
      // Every way a round can fail ends in ONE failure value and goes through the planner.
      let failure: { status: number; code: string; retryAfterMs?: number | null } | null = null
      let accessChanged = false
      try {
        const ticket = this.opts.openTicket
          ? await this.opts.openTicket(this.life.signal)
          : (await dashApi.ticket(dashboardId, view, this.life.signal)).ticket
        if (this.stopped) return
        const outcome = await this.consume(ticket)
        if (this.stopped) return
        this.settle()
        if (outcome.kind === 'error') failure = { status: 0, code: outcome.code }
        else if (outcome.kind === 'reload') accessChanged = outcome.reason === 'access_changed'
      } catch (err) {
        if (this.stopped) return
        failure = err instanceof DashApiError
          ? { status: err.status, code: err.code, retryAfterMs: err.retryAfterMs }
          : { status: 0, code: 'network' }
      }
      if (failure?.code === 'grant_changed') this.conflicts += 1

      const plan = failure ? planAfterFailure(failure, this.backoff, this.conflicts, this.rnd) : planAfterEnd(this.backoff, this.rnd)
      // What the values may still be trusted for, see `Stale values` in the header.
      if (accessChanged || failure?.code === 'grant_changed' || (plan.kind === 'unavailable' && plan.retryMs === null)) this.dropValues()
      else this.markLost()

      if (plan.kind === 'unavailable') {
        linkStore.set({ phase: 'unavailable', code: plan.code })
        if (plan.retryMs === null) return
        await this.sleep(plan.retryMs)
      } else {
        linkStore.set({ phase: 'retrying' })
        this.backoff = plan.backoff
        await this.sleep(plan.delayMs)
        if (plan.refresh && !this.stopped) await refreshDocument()
      }
    }
  }

  /** Remove what this stream showed (and the connector list that went with it). */
  private dropValues(): void {
    clearTimeout(this.dropTimer)
    this.dropTimer = undefined
    this.feed.drop()
    connectorsStore.set([])
  }

  /**
   * The link is down: keep the last values (the page dims them) and arm the
   * limit after which they go. Measured from the last event that arrived.
   */
  private markLost(): void {
    if (this.dropTimer !== undefined) return
    const left = Math.max(0, this.lastEvent + STALE_LIMIT_MS - Date.now())
    this.dropTimer = setTimeout(() => {
      this.dropTimer = undefined
      this.dropValues()
    }, left)
  }

  private connectDefault = (ticket: string, signal: AbortSignal): Promise<Response> =>
    fetch(`${API_BASE}/dashboards/${encodeURIComponent(this.opts.dashboardId)}/stream?ticket=${encodeURIComponent(ticket)}`, {
      headers: { Accept: 'text/event-stream' },
      signal,
    })

  /** Read one connection to its end. Throws DashApiError when it could not be opened. */
  private async consume(ticket: string): Promise<Outcome> {
    const controller = new AbortController()
    this.current = controller
    this.watchdogFired = false
    const onStop = () => controller.abort()
    this.life.signal.addEventListener('abort', onStop)
    this.lastEvent = Date.now()
    try {
      let res: Response
      try {
        res = await (this.opts.connect ?? this.connectDefault)(ticket, controller.signal)
      } catch {
        if (this.stopped || this.watchdogFired) return { kind: 'ended' }
        throw new DashApiError(0, 'network', 'network')
      }
      if (!res.ok) throw await errorFromResponse(res)
      if (!res.body) throw new DashApiError(0, 'network', 'no body')

      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      const parser = new SseParser()
      this.reading = true
      for (;;) {
        let chunk: ReadableStreamReadResult<Uint8Array>
        try {
          chunk = await reader.read()
        } catch {
          // Aborted by stop() or the watchdog, or the connection broke: all end the same way.
          return { kind: 'ended' }
        }
        if (chunk.done) return { kind: 'ended' }
        this.lastEvent = Date.now()
        for (const message of parser.push(decoder.decode(chunk.value, { stream: true }))) {
          const outcome = this.handle(message)
          if (outcome) {
            controller.abort()
            return outcome
          }
        }
      }
    } finally {
      this.reading = false
      this.life.signal.removeEventListener('abort', onStop)
      if (this.current === controller) this.current = null
    }
  }

  private handle(message: SseMessage): Outcome | null {
    if (this.stopped) return { kind: 'ended' }
    let data: unknown
    try {
      data = JSON.parse(message.data)
    } catch (err) {
      console.error('extended-dashboards: bad stream event', message.event, err)
      return null
    }
    switch (message.event) {
      case 'snapshot': {
        const snapshot = data as SnapshotEvent
        // The snapshot replaces everything: values are current again.
        clearTimeout(this.dropTimer)
        this.dropTimer = undefined
        this.feed.applySnapshot(snapshot.states ?? {})
        connectorsStore.set(snapshot.connectors ?? [])
        this.openedAt = Date.now()
        linkStore.set({ phase: 'open' })
        return null
      }
      case 'state':
        this.feed.applyState(data as StateEvent)
        return null
      case 'status':
        connectorsStore.set((data as StatusEvent).connectors ?? [])
        return null
      case 'ping':
        setServerNow((data as PingEvent).now)
        return null
      // The poll in feeds.ts goes away when the host sends these.
      case 'timers':
        timersFeed.accept(data)
        return null
      case 'notices':
        noticesFeed.accept(data)
        return null
      case 'reload':
        return { kind: 'reload', reason: (data as Partial<ReloadEvent> | null)?.reason ?? null }
      case 'error':
        return { kind: 'error', code: (data as StreamErrorEvent).code ?? 'stream_error' }
      default:
        return null
    }
  }
}
