// `useCardData`: the server-side data of one card (weather, calendar, …).
//
//   GET /dashboards/{id}/cards/{card_id}/data?view=<view>  →  {type, data, fetched_at}
//
// Backends that do not have the route yet answer 404 or 405; that is
// `available: false`, not an error, so a card can show its calm "not available
// yet" state (and a build against an older backend keeps working).
import * as React from 'react'
import { DashApiError, dashApi } from './api'
import { getSession } from './session'

export interface CardDataState<T> {
  data: T | null
  /** when the host fetched it, epoch seconds */
  fetchedAt: number | null
  loading: boolean
  /** false once the backend has said it has no such route */
  available: boolean
  error: DashApiError | null
  /** fetch again now */
  reload(): void
}

/** Poll `cardId`'s data every `refreshMs` (default 60 s; 0 = once). Stops when the card unmounts. */
export function useCardData<T = unknown>(cardId: string, refreshMs = 60_000): CardDataState<T> {
  const [state, setState] = React.useState<Omit<CardDataState<T>, 'reload'>>({
    data: null, fetchedAt: null, loading: true, available: true, error: null,
  })
  const [nonce, setNonce] = React.useState(0)
  const reload = React.useCallback(() => setNonce((n) => n + 1), [])

  React.useEffect(() => {
    const session = getSession()
    if (!session) return
    let alive = true
    let timer: ReturnType<typeof setTimeout> | undefined
    const controller = new AbortController()
    const load = async () => {
      try {
        const body = await dashApi.cardData<T>(session.dashboardId, cardId, session.view, controller.signal)
        if (!alive) return
        if (body === null) {
          setState({ data: null, fetchedAt: null, loading: false, available: false, error: null })
          return // no route: do not keep asking
        }
        setState({ data: body.data, fetchedAt: body.fetched_at, loading: false, available: true, error: null })
      } catch (err) {
        if (!alive) return
        // keep the last good data on a failed refresh
        setState((old) => ({ ...old, loading: false, error: err instanceof DashApiError ? err : new DashApiError(0, 'network', 'network') }))
      }
      if (alive && refreshMs > 0) timer = setTimeout(load, refreshMs)
    }
    void load()
    return () => {
      alive = false
      controller.abort()
      clearTimeout(timer)
    }
  }, [cardId, refreshMs, nonce])

  return { ...state, reload }
}
