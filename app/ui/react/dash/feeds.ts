// Timers and notices: cards that have no entities.
//
// TODAY each feed polls its unchanged route (`GET /timers` → `{now, timers}`,
// `GET /notices` → `{notices}`) every 10 s while at least one component reads
// it, and right after our own mutations. LATER the host sends the same bodies
// as stream events named `timers` and `notices`; `stream.ts` already hands
// those events to `timersFeed.accept` / `noticesFeed.accept`. Switching over
// means deleting `poll` (the `fetch` option) and nothing else.
import * as React from 'react'
import { dashApi } from './api'
import { ValueStore } from './kv'
import { setServerNow } from './store'
import type { NoticeItem, NoticesBody, TimerItem, TimersBody } from './types'

export const POLL_MS = 10_000

export interface Feed<T> {
  store: ValueStore<T>
  /** put a body (from the stream event or a poll) into the store */
  accept(body: unknown): void
  /** fetch now (after a mutation) */
  refresh(): Promise<void>
  /** subscribe; polling runs while at least one subscriber exists */
  subscribe(listener: () => void): () => void
}

/**
 * ONE function per feed. `fetch` is the poll (remove it when the stream
 * carries the feed); `read` turns a body into the stored value.
 */
export function makeFeed<T>(opts: {
  empty: T
  fetch: () => Promise<unknown>
  read: (body: unknown) => T | null
  intervalMs?: number
}): Feed<T> {
  const store = new ValueStore<T>(opts.empty)
  let subscribers = 0
  let handle: ReturnType<typeof setInterval> | undefined
  let inflight: Promise<void> | null = null

  const accept = (body: unknown) => {
    const value = opts.read(body)
    if (value !== null) store.set(value)
  }
  const refresh = (): Promise<void> => {
    if (!inflight) {
      inflight = opts.fetch().then(accept, () => { /* keep what is shown; the next poll tries again */ }).finally(() => { inflight = null })
    }
    return inflight
  }
  const tick = () => {
    if (typeof document !== 'undefined' && document.hidden) return
    void refresh()
  }
  return {
    store,
    accept,
    refresh,
    subscribe(listener) {
      const off = store.subscribe(listener)
      if (subscribers++ === 0) {
        void refresh()
        handle = setInterval(tick, opts.intervalMs ?? POLL_MS)
      }
      return () => {
        off()
        if (--subscribers === 0) {
          clearInterval(handle)
          handle = undefined
        }
      }
    },
  }
}

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null

export const timersFeed = makeFeed<TimerItem[]>({
  empty: [],
  fetch: dashApi.timers,
  read: (body) => {
    if (!isRecord(body) || !Array.isArray((body as Partial<TimersBody>).timers)) return null
    if (typeof body.now === 'number') setServerNow(body.now)
    return (body as unknown as TimersBody).timers
  },
})

export const noticesFeed = makeFeed<NoticeItem[]>({
  empty: [],
  fetch: dashApi.notices,
  read: (body) => (isRecord(body) && Array.isArray((body as Partial<NoticesBody>).notices) ? (body as unknown as NoticesBody).notices : null),
})

const hookFor = <T,>(feed: Feed<T>) => (): T => React.useSyncExternalStore(feed.subscribe, feed.store.get)

/** Running timers of the caller's dashboards; use `serverNow()` from the store for countdowns. */
export const useTimers = hookFor(timersFeed)
/** Current notices. */
export const useNotices = hookFor(noticesFeed)

// Mutations: send, then refresh the feed so the change shows at once.
export async function createTimer(label: string, seconds: number, clientId: string | null = null, room: string | null = null): Promise<void> {
  await dashApi.createTimer(label, seconds, clientId, room)
  await timersFeed.refresh()
}
export async function deleteTimer(id: number): Promise<void> {
  await dashApi.deleteTimer(id)
  await timersFeed.refresh()
}
export async function dismissNotice(id: number): Promise<void> {
  await dashApi.dismissNotice(id)
  await noticesFeed.refresh()
}
