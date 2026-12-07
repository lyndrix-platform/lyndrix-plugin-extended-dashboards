// The live stream of one view: ticket → fetch-read SSE → store, and every way
// it can end.
//
//   ticket ──► GET …/stream?ticket= ──► snapshot / state / status / ping /
//                                        timers / notices ──► reload | end | error
//                    ▲                                              │
//                    └── re-read the dashboard, new ticket ◄── back off 1 s … 30 s
//
// EventSource is not used: it hides the HTTP status of a failed connect and
// cannot tell "forbidden" from "network". fetch gives both.
import { API_BASE, DashApiError, dashApi, errorFromResponse } from './api'
import { STREAM_BUSY_CODES, STREAM_FINAL_CODES } from './errors'
import { noticesFeed, timersFeed } from './feeds'
import { SseParser } from './sse'
import type { SseMessage } from './sse'
import { EntityFeed, connectorsStore, linkStore, setServerNow } from './store'
import type { PingEvent, SnapshotEvent, StateEvent, StatusEvent, StreamErrorEvent } from './types'

export const BACKOFF_MIN_MS = 1000
export const BACKOFF_MAX_MS = 30_000
/** Pings come every 15 s; no event for this long means the link is dead. */
export const SILENCE_MS = 50_000
/** How long a 429 / 503 stream limit waits before it tries again. */
export const BUSY_RETRY_MS = 30_000
/** `409 grant_changed` retries at once, but not forever. */
export const MAX_CONFLICTS = 3

export type Plan =
  | { kind: 'retry'; delayMs: number; refresh: boolean; backoff: number }
  | { kind: 'unavailable'; code: string; retryMs: number | null }

const doubled = (ms: number) => Math.min(ms * 2, BACKOFF_MAX_MS)

/** What to do after the stream ended without an error (reload event, or the connection just closed). */
export const planAfterEnd = (backoff: number): Plan => ({ kind: 'retry', delayMs: backoff, refresh: true, backoff: doubled(backoff) })

/**
 * What to do after a failure. `backoff` is the current wait, `conflicts` how
 * many `grant_changed` answers came in a row. Pure; the loop applies it.
 */
export function planAfterFailure(err: { status: number; code: string }, backoff: number, conflicts: number): Plan {
  if (err.code === 'grant_changed' && conflicts < MAX_CONFLICTS) {
    // Rights changed since the ticket: re-read the document, new ticket, no wait.
    return { kind: 'retry', delayMs: 0, refresh: true, backoff }
  }
  if (STREAM_FINAL_CODES.has(err.code)) return { kind: 'unavailable', code: err.code, retryMs: null }
  if (err.code === 'unauthorized') return { kind: 'unavailable', code: err.code, retryMs: null }
  if (STREAM_BUSY_CODES.has(err.code)) return { kind: 'unavailable', code: err.code, retryMs: BUSY_RETRY_MS }
  return { kind: 'retry', delayMs: backoff, refresh: true, backoff: doubled(backoff) }
}

type Outcome = { kind: 'ended' } | { kind: 'reload' } | { kind: 'error'; code: string }

export interface ViewStreamOptions {
  dashboardId: string
  view: string
  /** Re-read the dashboard document (rights or content may have changed). Never rejects. */
  refreshDocument: () => Promise<void>
}

export class ViewStream {
  private readonly feed = new EntityFeed()
  private readonly life = new AbortController()
  private current: AbortController | null = null
  private stopped = false
  private backoff = BACKOFF_MIN_MS
  private conflicts = 0
  private lastEvent = 0
  private reading = false
  private watchdogFired = false
  private watchdog: ReturnType<typeof setInterval> | undefined
  private wake: (() => void) | null = null

  constructor(private readonly opts: ViewStreamOptions) {}

  start(): void {
    linkStore.set({ phase: 'connecting' })
    this.watchdog = setInterval(this.checkSilence, 10_000)
    document.addEventListener('visibilitychange', this.onVisible)
    void this.run()
  }

  /** Close the connection and remove what this stream showed. Safe to call twice. */
  stop(): void {
    if (this.stopped) return
    this.stopped = true
    clearInterval(this.watchdog)
    document.removeEventListener('visibilitychange', this.onVisible)
    this.life.abort()
    this.wake?.()
    this.feed.drop()
    connectorsStore.set([])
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
    if (document.visibilityState === 'visible') this.checkSilence()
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
      let plan: Plan
      try {
        const ticket = await dashApi.ticket(dashboardId, view, this.life.signal)
        if (this.stopped) return
        const outcome = await this.consume(ticket.ticket)
        if (this.stopped) return
        plan = outcome.kind === 'error'
          ? planAfterFailure({ status: 0, code: outcome.code }, this.backoff, this.conflicts)
          : planAfterEnd(this.backoff)
      } catch (err) {
        if (this.stopped) return
        const failure = err instanceof DashApiError ? err : new DashApiError(0, 'network', 'network')
        if (failure.code === 'grant_changed') this.conflicts += 1
        plan = planAfterFailure(failure, this.backoff, this.conflicts)
      }

      if (plan.kind === 'unavailable') {
        this.feed.drop()
        connectorsStore.set([])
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
        res = await fetch(`${API_BASE}/dashboards/${encodeURIComponent(this.opts.dashboardId)}/stream?ticket=${encodeURIComponent(ticket)}`, {
          headers: { Accept: 'text/event-stream' },
          signal: controller.signal,
        })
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
        this.feed.applySnapshot(snapshot.states ?? {})
        connectorsStore.set(snapshot.connectors ?? [])
        this.backoff = BACKOFF_MIN_MS
        this.conflicts = 0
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
        return { kind: 'reload' }
      case 'error':
        return { kind: 'error', code: (data as StreamErrorEvent).code ?? 'stream_error' }
      default:
        return null
    }
  }
}
