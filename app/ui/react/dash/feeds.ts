// Timers and notices: cards that have no entities.
//
// The host sends both as stream events named `timers` (`{now, timers}`) and
// `notices` (`{notices}`) right after every snapshot and on every change, for
// a view that has such a card; `stream.ts` hands them to `accept`. The routes
// `GET /timers` and `GET /notices` (same bodies) are read once when the first
// card subscribes and after our own mutations, so a change shows at once even
// if the event is still on its way. There is no interval poll.
import * as React from 'react'
import { dashApi } from './api'
import { ValueStore } from './kv'
import { setServerNow } from './store'
import type { NoticeItem, NoticesBody, TimerItem, TimersBody } from './types'

export interface Feed<T> {
  store: ValueStore<T>
  /** put a body (from the stream event or a poll) into the store */
  accept(body: unknown): void
  /** fetch now (after a mutation) */
  refresh(): Promise<void>
  /** subscribe; the first subscriber triggers one fetch */
  subscribe(listener: () => void): () => void
}

/**
 * ONE function per feed. `fetch` reads the route once; `read` turns a body
 * (from the route or the stream event) into the stored value.
 */
export function makeFeed<T>(opts: {
  empty: T
  fetch: () => Promise<unknown>
  read: (body: unknown) => T | null
}): Feed<T> {
  const store = new ValueStore<T>(opts.empty)
  let subscribers = 0
  let inflight: Promise<void> | null = null

  const accept = (body: unknown) => {
    const value = opts.read(body)
    if (value !== null) store.set(value)
  }
  const refresh = (): Promise<void> => {
    if (!inflight) {
      inflight = opts.fetch().then(accept, () => { /* keep what is shown; the next stream event corrects it */ }).finally(() => { inflight = null })
    }
    return inflight
  }
  return {
    store,
    accept,
    refresh,
    subscribe(listener) {
      const off = store.subscribe(listener)
      if (subscribers++ === 0) void refresh()
      return () => {
        off()
        subscribers -= 1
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
