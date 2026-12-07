// Small hooks of the management pages: the clock for relative times, and
// loading remote data with automatic retries while the host starts.
import * as React from 'react'
import { DashApiError } from '../api'

// One interval for every relative time on the page.
const subscribers = new Set<() => void>()
let timer: ReturnType<typeof setInterval> | undefined
let tick = Math.floor(Date.now() / 1000)

function subscribe(listener: () => void): () => void {
  subscribers.add(listener)
  if (!timer) {
    timer = setInterval(() => {
      tick = Math.floor(Date.now() / 1000)
      subscribers.forEach((fn) => fn())
    }, 30_000)
  }
  return () => {
    subscribers.delete(listener)
    if (!subscribers.size && timer) {
      clearInterval(timer)
      timer = undefined
    }
  }
}

/** The current time in epoch seconds, refreshed every 30 s. */
export const useNow = (): number => React.useSyncExternalStore(subscribe, () => tick)

export interface Remote<T> {
  data: T | null
  error: DashApiError | null
  /** a request is running (the old data, if any, stays in `data`) */
  loading: boolean
  /** the host answered `not_ready`; another try is scheduled */
  starting: boolean
  reload: () => void
  /** replace the data without asking again */
  set: (value: T) => void
}

export const toApiError = (err: unknown): DashApiError =>
  err instanceof DashApiError ? err : new DashApiError(0, 'network', 'network')

const RETRY_DELAYS = [1500, 3000, 6000]

/**
 * Load `fetcher` on mount and whenever `key` changes. The previous data stays
 * visible while it reloads or when a reload fails. A `503 not_ready` is retried
 * three times by itself; after that `error` stays for a manual retry.
 */
export function useRemote<T>(fetcher: (signal: AbortSignal) => Promise<T>, key: string): Remote<T> {
  const [data, setData] = React.useState<T | null>(null)
  const [error, setError] = React.useState<DashApiError | null>(null)
  const [loading, setLoading] = React.useState(true)
  const [starting, setStarting] = React.useState(false)
  const [attempt, setAttempt] = React.useState(0)
  const fetchRef = React.useRef(fetcher)
  fetchRef.current = fetcher
  const manual = React.useRef(0)

  React.useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    let tries = 0
    const run = () => {
      setLoading(true)
      fetchRef.current(controller.signal).then(
        (value) => {
          if (controller.signal.aborted) return
          setData(value)
          setError(null)
          setStarting(false)
          setLoading(false)
        },
        (err) => {
          if (controller.signal.aborted) return
          const e = toApiError(err)
          if (e.code === 'not_ready' && tries < RETRY_DELAYS.length) {
            setStarting(true)
            timer = setTimeout(run, RETRY_DELAYS[tries++])
            return
          }
          setError(e)
          setStarting(false)
          setLoading(false)
        },
      )
    }
    run()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [key, attempt])

  const reload = React.useCallback(() => {
    manual.current++
    setAttempt((n) => n + 1)
  }, [])
  return { data, error, loading, starting, reload, set: setData }
}
