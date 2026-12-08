// The card catalog (`GET /cards`) loaded once per page session, before any card
// renders: it fills the schemas the built-in cards were declared with
// (cards/schemas.ts). A failure is retried like the dashboard document is.
//
// Later answers (packLoader.ts `refreshCatalog`: a dashboard opened, a reload event) fill the very same
// schema objects again in place, so a card file's `schema('<type>')` stays valid for the page's life.
import * as React from 'react'
import { DashApiError, dashApi } from './api'
import { isTransient, persistentRetry, planDocumentRetry } from './backoff'
import type { Failure, Random } from './backoff'
import { applyCatalog, markFetched } from './packLoader'
import type { DocState } from './useDashboard'

let loaded = false
let pending: Promise<void> | null = null

/** Load the catalog once; the promise is cached while it runs and after it succeeded, dropped when it fails. */
export function loadCatalog(): Promise<void> {
  if (!pending) {
    pending = dashApi.cards().then(
      (body) => {
        applyCatalog(body)
        markFetched()
        loaded = true
      },
      (err) => {
        pending = null
        throw err
      },
    )
  }
  return pending
}

export type CatalogState =
  | { phase: 'loading' }
  | { phase: 'ready' }
  /** nothing came: network or server trouble, retried; `nextAt` (epoch ms) is the next automatic try */
  | { phase: 'offline'; nextAt?: number }
  /** the server said no; retried slowly like the dashboard document */
  | { phase: 'error'; status: number; code: string; nextAt?: number }

export function useCatalog(options: { kiosk?: boolean; random?: Random } = {}): { state: CatalogState; retry: () => void } {
  const [state, setState] = React.useState<CatalogState>(loaded ? { phase: 'ready' } : { phase: 'loading' })
  const [attempt, setAttempt] = React.useState(0)
  const failures = React.useRef(0)
  const opts = React.useRef(options)
  opts.current = options
  const waiting = React.useRef(false)
  React.useEffect(() => {
    if (loaded) {
      setState({ phase: 'ready' })
      return
    }
    let alive = true
    let timer: ReturnType<typeof setTimeout> | undefined
    waiting.current = false
    loadCatalog().then(
      () => alive && setState({ phase: 'ready' }),
      (err) => {
        if (!alive) return
        const failure: Failure = err instanceof DashApiError ? { status: err.status, code: err.code, retryAfterMs: err.retryAfterMs } : { status: 0, code: 'network' }
        if (failure.code === 'unauthorized') return
        const plan = planDocumentRetry(failure, failures.current, persistentRetry(opts.current.kiosk === true), opts.current.random)
        failures.current += 1
        const nextAt = plan ? Date.now() + plan.delayMs : undefined
        if (plan) {
          timer = setTimeout(() => {
            if (!isTransient(failure) && !persistentRetry(opts.current.kiosk === true)) waiting.current = true
            else setAttempt((n) => n + 1)
          }, plan.delayMs)
        } else {
          waiting.current = true
        }
        setState(isTransient(failure) ? { phase: 'offline', nextAt } : { phase: 'error', status: failure.status, code: failure.code ?? 'http_error', nextAt })
      },
    )
    const onVisible = () => {
      if (document.visibilityState === 'visible' && waiting.current) setAttempt((n) => n + 1)
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      alive = false
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [attempt])
  return { state, retry: () => setAttempt((n) => n + 1) }
}

/** What the page shows: the document's state, held back (loading, or the catalog's failure) until the catalog is there. */
export function gateOnCatalog(doc: DocState, catalog: CatalogState): DocState {
  if (doc.phase !== 'ready' || catalog.phase === 'ready') return doc
  if (catalog.phase === 'loading') return { phase: 'loading' }
  if (catalog.phase === 'offline') return { phase: 'offline', ...(catalog.nextAt !== undefined ? { nextAt: catalog.nextAt } : {}) }
  return { phase: 'error', status: catalog.status, code: catalog.code, ...(catalog.nextAt !== undefined ? { nextAt: catalog.nextAt } : {}) }
}
