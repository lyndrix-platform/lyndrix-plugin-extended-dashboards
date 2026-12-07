// Load something now, every `refreshMs`, and when the tab becomes visible
// again (a hidden tab does not poll). Keeps the last good result when a
// refresh fails.
import * as React from 'react'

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
    const run = async () => {
      if (running) return
      running = true
      clearTimeout(timer)
      try {
        const data = await loadRef.current()
        failures = 0
        if (alive) setState({ data, failed: false })
      } catch {
        failures += 1
        if (alive) setState((old) => ({ ...old, failed: true }))
      } finally {
        running = false
        last = Date.now()
        const wait = failures === 0 ? refreshMs : Math.min(refreshMs, RETRY_MS[Math.min(failures, RETRY_MS.length) - 1])
        if (alive) timer = setTimeout(() => void run(), wait)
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
