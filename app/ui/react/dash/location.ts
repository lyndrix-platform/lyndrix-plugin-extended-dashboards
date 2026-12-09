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

export type ManageTab = 'documents' | 'sources' | 'access' | 'accounts'
export const MANAGE_TABS: readonly ManageTab[] = ['documents', 'sources', 'access', 'accounts']

/** What the management page shows: a tab, the editor of one document, or the new-document flow. */
export type ManageView =
  | { page: 'tab'; tab: ManageTab }
  | { page: 'editor'; source: string; path: string }
  | { page: 'new' }

export type Address =
  | { kind: 'legacy' }
  | { kind: 'manage'; view: ManageView }
  | { kind: 'dashboard'; id: string; view: string | null; kiosk: boolean }
  /** the dashboard list is needed to decide */
  | { kind: 'loading' }
  /** exactly one dashboard and no `?overview=1`: open it, writing `?dashboard=` with replaceState */
  | { kind: 'redirect'; id: string }
  | { kind: 'overview' }

/**
 * `search` is `location.search`; `dashboards` is the caller's list (null while
 * it is not loaded, which only matters when the address names no dashboard).
 * `legacyWall` says whether the old wall is set up on this installation (null
 * while that is not known); it only matters for a bare kiosk address.
 */
export function resolveAddress(search: string, dashboards: Pick<DashboardSummary, 'id'>[] | null, legacyWall: boolean | null = false): Address {
  const params = new URLSearchParams(search)
  if (params.get('legacy') === '1') return { kind: 'legacy' }
  if (params.get('manage') === '1') return { kind: 'manage', view: parseManageView(params) }
  const id = params.get('dashboard')
  if (id) return { kind: 'dashboard', id, view: params.get('view') || null, kiosk: params.get('kiosk') === '1' }
  if (params.get('overview') === '1') return { kind: 'overview' }
  if (params.get('kiosk') === '1') {
    // A wall tablet set up for the old wall: it keeps showing that wall until its address names a dashboard.
    if (legacyWall === null) return { kind: 'loading' }
    if (legacyWall) return { kind: 'legacy' }
  }
  if (dashboards === null) return { kind: 'loading' }
  if (dashboards.length === 1) return { kind: 'redirect', id: dashboards[0].id }
  return { kind: 'overview' }
}

/**
 * `?kiosk=1` naming no page: the address the wall tablets were given before
 * there were dashboards (usually `?kiosk=1&client=<tablet>`). Where the old
 * wall is set up it still opens that wall, so an upgrade does not change what
 * a tablet on the wall shows.
 */
export const isBareKiosk = (search: string): boolean => {
  const params = new URLSearchParams(search)
  return params.get('kiosk') === '1' && !params.get('dashboard') && params.get('overview') !== '1' && params.get('manage') !== '1' && params.get('legacy') !== '1'
}

/** Does this address need the dashboard list to be resolved? */
export const needsList = (search: string): boolean => {
  const params = new URLSearchParams(search)
  return params.get('legacy') !== '1' && params.get('manage') !== '1' && !params.get('dashboard')
}

/** `?manage=1` variants: `&new=1`, `&doc=<source>/<path>`, else `&tab=` (documents when missing or unknown). */
export function parseManageView(params: URLSearchParams): ManageView {
  if (params.get('new') === '1') return { page: 'new' }
  const doc = params.get('doc')
  if (doc) {
    const slash = doc.indexOf('/')
    if (slash > 0 && slash < doc.length - 1) return { page: 'editor', source: doc.slice(0, slash), path: doc.slice(slash + 1) }
  }
  const tab = params.get('tab') as ManageTab | null
  return { page: 'tab', tab: tab && MANAGE_TABS.includes(tab) ? tab : 'documents' }
}

/** The query string for a management view, keeping unrelated keys (`lang`, `theme`, …) of `base`. */
export function manageSearch(view: ManageView, base: string = ''): string {
  const patch: Record<string, string | null> = { manage: '1', dashboard: null, view: null, overview: null, kiosk: null, tab: null, doc: null, new: null }
  if (view.page === 'new') patch.new = '1'
  else if (view.page === 'editor') patch.doc = `${view.source}/${view.path}`
  else if (view.tab !== 'documents') patch.tab = view.tab
  return patchSearch(base, patch)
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
  lastSearch = window.location.search
  const onPop = () => {
    // The browser moved already; a guard may undo that and ask first.
    if (guard && window.location.search !== lastSearch && guard(window.location.search, 'pop')) return
    emit()
  }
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

// A page with unsaved work (the editor) can hold a navigation. The guard gets
// the address that was asked for and `pop` when it came from the browser's
// back/forward buttons (the URL has already changed then); it returns true to
// hold the navigation and is then responsible for undoing a `pop` and for
// calling `navigateSearch(search, mode, true)` once the user agrees.
export type NavigationGuard = (nextSearch: string, origin: 'push' | 'replace' | 'pop') => boolean
let guard: NavigationGuard | null = null

/** Install (or with null remove) the one navigation guard; returns what to call to remove exactly this one. */
export function setNavigationGuard(next: NavigationGuard | null): () => void {
  guard = next
  return () => {
    if (guard === next) guard = null
  }
}

/**
 * Go to another query string of the plugin page. `push` adds a history entry
 * (back returns), `replace` rewrites the current one. `force` skips the guard.
 */
export function navigateSearch(search: string, mode: 'push' | 'replace' = 'push', force = false): void {
  if (!force && guard && guard(search, mode)) return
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
