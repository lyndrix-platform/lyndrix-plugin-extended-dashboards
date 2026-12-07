// The address of the plugin page: a tiny location store, and the pure rule
// that decides what an address shows.
//
// The plugin page lives at one shell route; everything else is in the query
// string (`?dashboard=<id>&view=<id>`, `?overview=1`, `?legacy=1`, `?kiosk=1`).
// The shell's router owns history, so nothing global is patched: we call
// history.pushState / replaceState ourselves and tell our own listeners, and
// we hear the shell's navigations through the Navigation API where it exists
// or a throttled click listener where it does not.
import * as React from 'react'
import type { DashboardSummary } from './types'

// ─── Pure: what does an address show? ────────────────────────────────────────

export type Address =
  | { kind: 'legacy' }
  | { kind: 'dashboard'; id: string; view: string | null; kiosk: boolean }
  /** the dashboard list is needed to decide */
  | { kind: 'loading' }
  /** exactly one dashboard and no `?overview=1`: open it, writing `?dashboard=` with replaceState */
  | { kind: 'redirect'; id: string }
  | { kind: 'overview' }

/**
 * `search` is `location.search`; `dashboards` is the caller's list (null while
 * it is not loaded, which only matters when the address names no dashboard).
 */
export function resolveAddress(search: string, dashboards: Pick<DashboardSummary, 'id'>[] | null): Address {
  const params = new URLSearchParams(search)
  if (params.get('legacy') === '1') return { kind: 'legacy' }
  const id = params.get('dashboard')
  if (id) return { kind: 'dashboard', id, view: params.get('view') || null, kiosk: params.get('kiosk') === '1' }
  if (params.get('overview') === '1') return { kind: 'overview' }
  if (dashboards === null) return { kind: 'loading' }
  if (dashboards.length === 1) return { kind: 'redirect', id: dashboards[0].id }
  return { kind: 'overview' }
}

/** Does this address need the dashboard list to be resolved? */
export const needsList = (search: string): boolean => {
  const params = new URLSearchParams(search)
  return params.get('legacy') !== '1' && !params.get('dashboard')
}

/** `search` with `patch` applied (null removes a key); other keys, `kiosk` and `lang` included, stay. */
export function patchSearch(search: string, patch: Record<string, string | null>): string {
  const params = new URLSearchParams(search)
  for (const [key, value] of Object.entries(patch)) {
    if (value === null) params.delete(key)
    else params.set(key, value)
  }
  const text = params.toString()
  return text ? `?${text}` : ''
}

// ─── Browser: the location store ─────────────────────────────────────────────

type Listener = () => void
const listeners = new Set<Listener>()
let teardown: (() => void) | null = null

let lastSearch = ''
const emit = () => {
  lastSearch = window.location.search
  listeners.forEach((listener) => listener())
}

function attach(): () => void {
  const onPop = () => emit()
  window.addEventListener('popstate', onPop)

  const nav = (window as unknown as { navigation?: EventTarget }).navigation
  let offNav: (() => void) | null = null
  let offClick: (() => void) | null = null
  if (nav) {
    // `navigatesuccess` fires after the URL changed, also for router pushes.
    nav.addEventListener('navigatesuccess', onPop)
    offNav = () => nav.removeEventListener('navigatesuccess', onPop)
  } else {
    // No Navigation API: the shell's router changes the URL inside a click
    // handler, so look once per frame after clicks.
    lastSearch = window.location.search
    let frame = 0
    const onClick = () => {
      if (frame) return
      frame = window.requestAnimationFrame(() => {
        frame = 0
        if (window.location.search !== lastSearch) emit()
      })
    }
    document.addEventListener('click', onClick, true)
    offClick = () => {
      document.removeEventListener('click', onClick, true)
      if (frame) window.cancelAnimationFrame(frame)
    }
  }
  return () => {
    window.removeEventListener('popstate', onPop)
    offNav?.()
    offClick?.()
  }
}

function subscribe(listener: Listener): () => void {
  listeners.add(listener)
  if (!teardown) teardown = attach()
  return () => {
    listeners.delete(listener)
    if (!listeners.size && teardown) {
      teardown()
      teardown = null
    }
  }
}

/** The current `location.search`; re-renders when it changes, however it changed. */
export const useSearch = (): string => React.useSyncExternalStore(subscribe, () => window.location.search)

/**
 * Go to another query string of the plugin page. `push` adds a history entry
 * (back returns), `replace` rewrites the current one.
 */
export function navigateSearch(search: string, mode: 'push' | 'replace' = 'push'): void {
  const url = `${window.location.pathname}${search}${window.location.hash}`
  if (mode === 'replace') window.history.replaceState(window.history.state, '', url)
  else window.history.pushState(window.history.state, '', url)
  emit()
}

/** Leave the plugin page for another route of the shell (the router picks it up through popstate). */
export function navigatePath(path: string): void {
  window.history.pushState({}, '', path)
  window.dispatchEvent(new PopStateEvent('popstate'))
}

/** Is this click a plain left click the page should handle itself (no new tab, no download)? */
export function isPlainClick(event: { button: number; metaKey: boolean; ctrlKey: boolean; shiftKey: boolean; altKey: boolean }): boolean {
  return event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey
}
