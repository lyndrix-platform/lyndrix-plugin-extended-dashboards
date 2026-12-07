// The card catalog (`GET /cards`) loaded once per page session, before any card
// renders: it fills the schemas the built-in cards were declared with
// (cards/schemas.ts). A failure is retried like the dashboard document is.
import * as React from 'react'
import { DashApiError, dashApi } from './api'
import { fillCatalog } from './cards/schemas'
import type { DocState } from './useDashboard'

let loaded = false
let pending: Promise<void> | null = null

/** Load the catalog once; the promise is cached while it runs and after it succeeded, dropped when it fails. */
export function loadCatalog(): Promise<void> {
  if (!pending) {
    pending = dashApi.cards().then(
      (body) => {
        fillCatalog(body.cards)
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
  /** nothing came: network or server trouble, retried */
  | { phase: 'offline' }
  /** the server said no */
  | { phase: 'error'; status: number; code: string }

const RETRY_MS = 5000
const transient = (err: unknown): boolean => !(err instanceof DashApiError) || err.status === 0 || err.status >= 500

export function useCatalog(): { state: CatalogState; retry: () => void } {
  const [state, setState] = React.useState<CatalogState>(loaded ? { phase: 'ready' } : { phase: 'loading' })
  const [attempt, setAttempt] = React.useState(0)
  React.useEffect(() => {
    if (loaded) {
      setState({ phase: 'ready' })
      return
    }
    let alive = true
    let timer: ReturnType<typeof setTimeout> | undefined
    loadCatalog().then(
      () => alive && setState({ phase: 'ready' }),
      (err) => {
        if (!alive) return
        if (transient(err)) {
          setState({ phase: 'offline' })
          timer = setTimeout(() => setAttempt((n) => n + 1), RETRY_MS)
        } else {
          const e = err as DashApiError
          setState({ phase: 'error', status: e.status, code: e.code })
        }
      },
    )
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [attempt])
  return { state, retry: () => setAttempt((n) => n + 1) }
}

/** What the page shows: the document's state, held back (loading, or the catalog's failure) until the catalog is there. */
export function gateOnCatalog(doc: DocState, catalog: CatalogState): DocState {
  if (doc.phase !== 'ready' || catalog.phase === 'ready') return doc
  if (catalog.phase === 'loading') return { phase: 'loading' }
  if (catalog.phase === 'offline') return { phase: 'offline' }
  return { phase: 'error', status: catalog.status, code: catalog.code }
}
