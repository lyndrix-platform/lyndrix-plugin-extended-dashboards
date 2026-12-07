// Load something now, every `refreshMs`, and when the tab becomes visible
// again (a hidden tab does not poll). Keeps the last good result when a
// refresh fails.
import * as React from 'react'
import { DashApiError } from '../../api'

export interface Refreshed<T> {
  data: T | null
  /** the latest attempt failed (data, if any, is from an earlier one) */
  failed: boolean
}

/** Not more often than this when the tab comes back. */
const VISIBLE_MIN_GAP_MS = 30_000
/**
 * After a failure, try again sooner than the regular interval: the first
 * query can run before the view's stream has asked the connector for the
 * entities (`unknown_entity`), and a connector may be down for a minute.
 */
const RETRY_MS = [3_000, 10_000, 30_000, 60_000]

/** A failure no retry can fix (a broken entity id): the card shows its error state and stops asking. */
export const isPermanent = (err: unknown): boolean => err instanceof DashApiError && err.code === 'bad_entity'

/** When to try again after a load; null = never (until the card's inputs change). */
export function retryDelay(failures: number, refreshMs: number, permanent: boolean): number | null {
  if (permanent) return null
  return failures === 0 ? refreshMs : Math.min(refreshMs, RETRY_MS[Math.min(failures, RETRY_MS.length) - 1])
}

/** The error to throw when every part of a load failed: the permanent one when all of them are, else a plain one. */
export function failureOf(reasons: unknown[], message: string): Error {
  return reasons.length > 0 && reasons.every(isPermanent) ? (reasons[0] as Error) : new Error(message)
}

export function useRefreshed<T>(load: () => Promise<T>, refreshMs: number, enabled: boolean, resetKey: string): Refreshed<T> {
  const [state, setState] = React.useState<Refreshed<T>>({ data: null, failed: false })
  const loadRef = React.useRef(load)
  loadRef.current = load

  React.useEffect(() => {
    if (!enabled) return
    let alive = true
    let timer: ReturnType<typeof setTimeout> | undefined
    let last = 0
    let running = false
    let failures = 0
    let permanent = false
    const run = async () => {
      if (running) return
      running = true
      clearTimeout(timer)
      try {
        const data = await loadRef.current()
        failures = 0
        permanent = false
        if (alive) setState({ data, failed: false })
      } catch (err) {
        failures += 1
        permanent = isPermanent(err)
        if (alive) setState((old) => ({ ...old, failed: true }))
      } finally {
        running = false
        last = Date.now()
        const wait = retryDelay(failures, refreshMs, permanent)
        if (alive && wait !== null) timer = setTimeout(() => void run(), wait)
      }
    }
    const onVisible = () => {
      if (document.visibilityState === 'visible' && Date.now() - last >= VISIBLE_MIN_GAP_MS) void run()
    }
    document.addEventListener('visibilitychange', onVisible)
    void run()
    return () => {
      alive = false
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [refreshMs, enabled, resetKey])

  return state
}
