// Loading the dashboard document and the dashboard list.
import * as React from 'react'
import { DashApiError, dashApi } from './api'
import type { DashboardResponse, DashboardSummary } from './types'

export type DocState =
  | { phase: 'loading' }
  /** `offline`: the last good document stays on screen while the server cannot be reached */
  | { phase: 'ready'; data: DashboardResponse; offline: boolean }
  /** nothing to show and nothing came: network or server trouble */
  | { phase: 'offline' }
  /** the server said no: 403, 404, … (`code` is the host's code) */
  | { phase: 'error'; status: number; code: string }

const RETRY_MS = 5000

/** An error worth retrying: no answer, or the server is unwell. */
const transient = (err: unknown): boolean => !(err instanceof DashApiError) || err.status === 0 || err.status >= 500

export function useDashboardDoc(id: string): { state: DocState; refresh: () => Promise<void>; retry: () => void } {
  const [state, setState] = React.useState<DocState>({ phase: 'loading' })
  const etag = React.useRef<string | null>(null)
  const current = React.useRef(id)
  const inflight = React.useRef<Promise<void> | null>(null)
  const timer = React.useRef<ReturnType<typeof setTimeout>>()
  const alive = React.useRef(true)

  const load = React.useCallback((): Promise<void> => {
    if (inflight.current) return inflight.current
    const forId = current.current
    const job = (async () => {
      clearTimeout(timer.current)
      try {
        const result = await dashApi.dashboard(forId, etag.current)
        if (!alive.current || forId !== current.current) return
        if (result.status === 'ok') {
          etag.current = result.httpEtag
          setState({ phase: 'ready', data: result.data, offline: false })
        } else {
          setState((old) => (old.phase === 'ready' && old.offline ? { ...old, offline: false } : old))
        }
      } catch (err) {
        if (!alive.current || forId !== current.current) return
        if (transient(err)) {
          setState((old) => (old.phase === 'ready' ? { ...old, offline: true } : { phase: 'offline' }))
          timer.current = setTimeout(() => void load(), RETRY_MS)
        } else {
          const e = err as DashApiError
          setState({ phase: 'error', status: e.status, code: e.code })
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
    setState({ phase: 'loading' })
    void load()
    return () => {
      alive.current = false
      clearTimeout(timer.current)
    }
  }, [id, load])

  return { state, refresh: load, retry: () => void load() }
}

export type ListState =
  | { phase: 'loading'; items: DashboardSummary[] | null }
  | { phase: 'ready'; items: DashboardSummary[] }
  | { phase: 'error'; status: number; code: string; items: DashboardSummary[] | null }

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
