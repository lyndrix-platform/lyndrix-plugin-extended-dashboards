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
 * What follows a failed old-wall question. Pure.
 *   a number  wait this long, then ask again
 *   'no'      the failure is an answer: 403, the account may not read the plugin's status
 *   'stop'    401: the session ended and the API client is already on its way to /login; asking again
 *             would only repeat that
 */
export function legacyWallRetry(failure: Failure, attempt: number, rnd: Random = Math.random): number | 'no' | 'stop' {
  if (failure.status === 401) return 'stop'
  if (failure.status === 403) return 'no'
  return planDocumentRetry(failure, attempt, true, rnd)?.delayMs ?? 30_000
}

/**
 * Is the old wall set up here? Null while that is not known. Asked only while
 * `enabled` (a bare kiosk address, see `isBareKiosk`); otherwise the answer is
 * "no" without a request. A wall tablet may boot before the network or the
 * server is there, and it must not fall onto the dashboard list because one
 * question failed: every failure is asked again (growing, jittered waits)
 * until an answer comes. The exceptions: 403 counts as "no" (who may not read
 * the plugin's status may not see the old wall either), and after a 401 the
 * API client leaves for the login page, so nothing more is asked.
 */
export function useLegacyWall(enabled: boolean): boolean | null {
  const [known, setKnown] = React.useState<boolean | null>(null)
  React.useEffect(() => {
    if (!enabled) return
    const life = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    let attempt = 0
    const ask = (): void => {
      dashApi.legacyWall(life.signal).then(
        (configured) => !life.signal.aborted && setKnown(configured),
        (err) => {
          if (life.signal.aborted) return
          const failure = { status: err instanceof DashApiError ? err.status : 0, code: err instanceof DashApiError ? err.code : 'network' }
          const next = legacyWallRetry(failure, attempt++)
          if (next === 'stop') return
          if (next === 'no') return setKnown(false)
          timer = setTimeout(ask, next)
        },
      )
    }
    ask()
    return () => {
      life.abort()
      clearTimeout(timer)
    }
  }, [enabled])
  return enabled ? known : false
}

/** The caller's dashboards. Loads when `enabled` turns on; keeps the last list while it reloads. */
export function useDashboardList(enabled: boolean): { state: ListState; retry: () => void } {
  const [state, setState] = React.useState<ListState>({ phase: 'loading', items: null })
  const [attempt, setAttempt] = React.useState(0)
  React.useEffect(() => {
    if (!enabled) return
    let alive = true
    setState((old) => (old.phase === 'ready' ? old : { phase: 'loading', items: old.items }))
    dashApi.list().then(
      (items) => alive && setState({ phase: 'ready', items }),
      (err) => alive && setState((old) => ({
        phase: 'error',
        status: err instanceof DashApiError ? err.status : 0,
        code: err instanceof DashApiError ? err.code : 'network',
        items: old.items,
      })),
    )
    return () => {
      alive = false
    }
  }, [enabled, attempt])
  return { state, retry: () => setAttempt((n) => n + 1) }
}
