// Loading the dashboard document and the dashboard list.
import * as React from 'react'
import { DashApiError, dashApi } from './api'
import { isTransient, persistentRetry, planDocumentRetry } from './backoff'
import type { Failure, Random } from './backoff'
import type { DashboardResponse, DashboardSummary } from './types'

export type DocState =
  | { phase: 'loading' }
  /** `offline`: the last good document stays on screen while the server cannot be reached */
  | { phase: 'ready'; data: DashboardResponse; offline: boolean }
  /** nothing to show and nothing came: network or server trouble; `nextAt` (epoch ms) is the next automatic try */
  | { phase: 'offline'; nextAt?: number }
  /** the server said no: 403, 404, … (`code` is the host's code); `nextAt` as above, absent when no try is planned */
  | { phase: 'error'; status: number; code: string; nextAt?: number }

export interface DocOptions {
  /** a kiosk keeps trying whatever the server says; other pages only while the tab is visible */
  kiosk?: boolean
  /** random source of the retry jitter (tests) */
  random?: Random
}

const failureOf = (err: unknown): Failure =>
  err instanceof DashApiError ? { status: err.status, code: err.code, retryAfterMs: err.retryAfterMs } : { status: 0, code: 'network' }

export function useDashboardDoc(id: string, options: DocOptions = {}): { state: DocState; refresh: () => Promise<void>; retry: () => void } {
  const [state, setState] = React.useState<DocState>({ phase: 'loading' })
  const etag = React.useRef<string | null>(null)
  const current = React.useRef(id)
  const inflight = React.useRef<Promise<void> | null>(null)
  const timer = React.useRef<ReturnType<typeof setTimeout>>()
  const alive = React.useRef(true)
  const failures = React.useRef(0)
  // A refused read waits for the tab to show again instead of a timer.
  const waiting = React.useRef(false)
  const opts = React.useRef(options)
  opts.current = options

  const load = React.useCallback((): Promise<void> => {
    if (inflight.current) return inflight.current
    const forId = current.current
    const job = (async () => {
      clearTimeout(timer.current)
      waiting.current = false
      try {
        const result = await dashApi.dashboard(forId, etag.current)
        if (!alive.current || forId !== current.current) return
        failures.current = 0
        if (result.status === 'ok') {
          etag.current = result.httpEtag
          setState({ phase: 'ready', data: result.data, offline: false })
        } else {
          setState((old) => (old.phase === 'ready' && old.offline ? { ...old, offline: false } : old))
        }
      } catch (err) {
        if (!alive.current || forId !== current.current) return
        const failure = failureOf(err)
        // 401 has already sent the page to the login.
        if (failure.code === 'unauthorized') return
        const plan = planDocumentRetry(failure, failures.current, persistentRetry(opts.current.kiosk === true), opts.current.random)
        failures.current += 1
        const nextAt = plan ? Date.now() + plan.delayMs : undefined
        if (plan) {
          timer.current = setTimeout(() => {
            if (!isTransient(failure) && !persistentRetry(opts.current.kiosk === true)) waiting.current = true
            else void load()
          }, plan.delayMs)
        } else {
          waiting.current = true
        }
        if (isTransient(failure)) {
          setState((old) => (old.phase === 'ready' ? { ...old, offline: true } : { phase: 'offline', nextAt }))
        } else {
          setState({ phase: 'error', status: failure.status, code: failure.code ?? 'http_error', nextAt })
        }
      } finally {
        inflight.current = null
      }
    })()
    inflight.current = job
    return job
  }, [])

  React.useEffect(() => {
    alive.current = true
    current.current = id
    etag.current = null
    inflight.current = null
    failures.current = 0
    setState({ phase: 'loading' })
    void load()
    const onVisible = () => {
      if (document.visibilityState === 'visible' && waiting.current) void load()
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      alive.current = false
      clearTimeout(timer.current)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [id, load])

  return { state, refresh: load, retry: () => void load() }
}

export type ListState =
  | { phase: 'loading'; items: DashboardSummary[] | null }
  | { phase: 'ready'; items: DashboardSummary[] }
  | { phase: 'error'; status: number; code: string; items: DashboardSummary[] | null }

/**
 * When to ask for the dashboard list again after failure number `attempt`
 * (0 = the first), in milliseconds; null = not on a timer. Pure.
 *
 * Only a kiosk asks again on its own: a wall tablet may boot before the
 * network or the server is there, and nobody stands in front of it to press
 * "retry". It keeps asking whatever the answer was (growing, jittered waits),
 * except after a 401: the API client is already on its way to the login page.
 */
export function listRetryDelay(failure: Failure, attempt: number, kiosk: boolean, rnd: Random = Math.random): number | null {
  if (!kiosk || failure.status === 401) return null
  return planDocumentRetry(failure, attempt, true, rnd)?.delayMs ?? null
}

/**
 * The caller's dashboards. Loads when `enabled` turns on; keeps the last list
 * while it reloads. A kiosk repeats a failed read by itself (`listRetryDelay`).
 */
export function useDashboardList(enabled: boolean, options: { kiosk?: boolean } = {}): { state: ListState; retry: () => void } {
  const [state, setState] = React.useState<ListState>({ phase: 'loading', items: null })
  const [attempt, setAttempt] = React.useState(0)
  const failures = React.useRef(0)
  const kiosk = options.kiosk === true
  React.useEffect(() => {
    if (!enabled) return
    let alive = true
    let timer: ReturnType<typeof setTimeout> | undefined
    setState((old) => (old.phase === 'ready' ? old : { phase: 'loading', items: old.items }))
    dashApi.list().then(
      (items) => {
        if (!alive) return
        failures.current = 0
        setState({ phase: 'ready', items })
      },
      (err) => {
        if (!alive) return
        const failure = failureOf(err)
        setState((old) => ({ phase: 'error', status: failure.status, code: failure.code ?? 'network', items: old.items }))
        const delay = listRetryDelay(failure, failures.current++, kiosk)
        if (delay !== null) timer = setTimeout(() => setAttempt((n) => n + 1), delay)
      },
    )
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [enabled, attempt, kiosk])
  return { state, retry: () => setAttempt((n) => n + 1) }
}
