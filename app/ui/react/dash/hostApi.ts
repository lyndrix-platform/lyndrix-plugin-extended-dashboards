// The API cards are written against, also published as `window.__lyndrix_dashboard`.
//
// A card bundles no store of its own and talks to no API directly: it reads
// state through the hooks and acts through `call` / `query`. Built-in cards
// import the same functions from here; third-party cards get the same object
// from the window global, so one card can move between the two worlds.
import * as React from 'react'
import i18n from 'i18next'
import { dashApi } from './api'
import { call } from './actions'
import { useCardData } from './cardData'
import { createTimer, deleteTimer, dismissNotice, useNotices, useTimers } from './feeds'
import { Icon } from './icons'
import { navigatePath, navigateSearch } from './location'
import { canDo, getSession } from './session'
import { serverNow, useBusy, useConnectors, useEntities, useEntity, useLink, useLinkOpen } from './store'
import { closeSheet, openSheet, showToast } from './uiState'
import type { ToastTone } from './uiState'
import { MoreInfo } from './ui/MoreInfo'
import type { QueryKind } from './types'

export const NAMESPACE = 'extended_dashboards'

/** Translate a key of the plugin's namespace (`dash.…`). */
export function t(key: string, params?: Record<string, unknown>): string {
  return i18n.t(key, { ns: NAMESPACE, ...params }) as string
}

/** A JSON query of the open dashboard (`history`, `calendar`, `todo`, `registries`). */
function query<T = unknown>(kind: Exclude<QueryKind, 'image'>, params?: Record<string, unknown>): Promise<T>
/** An image query answers the picture's bytes. */
function query(kind: 'image', params: Record<string, unknown>): Promise<Blob>
function query(kind: QueryKind, params: Record<string, unknown> = {}): Promise<unknown> {
  const session = getSession()
  if (!session) return Promise.reject(new Error('no dashboard is open'))
  return kind === 'image' ? dashApi.queryImage(session.dashboardId, params) : dashApi.query(session.dashboardId, kind, params)
}
export { query }

/**
 * Open the more-info dialog of an entity (name, state, attributes; on/off for a
 * switchable light). `title` replaces the entity's own name, e.g. the card's `name`.
 */
export const openMore = (entityId: string, title?: string): void =>
  openSheet(() => React.createElement(MoreInfo, { entityId, title }))

/**
 * Go somewhere. `?dashboard=x&view=y` (a query string) stays on the plugin
 * page; anything else is a path of the shell (`/apps/…`).
 */
export function navigate(path: string): void {
  if (path.startsWith('?')) navigateSearch(path)
  else navigatePath(path)
}

/** Show an already translated text for a few seconds. */
export const toast = (text: string, tone: ToastTone = 'info'): void => showToast({ tone, text })

export interface HostApi {
  useEntity: typeof useEntity
  useEntities: typeof useEntities
  useBusy: typeof useBusy
  /** Is the live stream open? Only for marking shown state as possibly stale; controls do not wait for it. */
  useLinkOpen: typeof useLinkOpen
  useLink: typeof useLink
  useConnectors: typeof useConnectors
  useTimers: typeof useTimers
  useNotices: typeof useNotices
  /** Server-side data of one card (`GET …/cards/{id}/data`); `available: false` while the backend lacks the route. */
  useCardData: typeof useCardData
  createTimer: typeof createTimer
  deleteTimer: typeof deleteTimer
  dismissNotice: typeof dismissNotice
  /** server time in ms (corrected by the host's clock) */
  serverNow: typeof serverNow
  call: typeof call
  /** may this action be offered for the entity (card schema, read-only, allowed actions)? */
  canDo: typeof canDo
  query: typeof query
  openMore: typeof openMore
  /** open a popup in the shared frame; one at a time, closed on view change and unmount */
  openSheet: typeof openSheet
  closeSheet: typeof closeSheet
  navigate: typeof navigate
  toast: typeof toast
  Icon: typeof Icon
  t: typeof t
}

/** What the window global carries: the host API plus imperative registration (card bundles, dev overrides). */
export interface WindowHostApi extends HostApi {
  registerCard(type: string, definition: import('./contract').CardDefinition): void
}

export const hostApi: HostApi = {
  useEntity, useEntities, useBusy, useLinkOpen, useLink, useConnectors, useTimers, useNotices, useCardData,
  createTimer, deleteTimer, dismissNotice, serverNow, call, canDo, query, openMore, openSheet, closeSheet, navigate, toast,
  Icon, t,
}

/** `registerCard` comes in as a parameter: the registry imports the built-in cards, which import this module. */
export function installHostApi(registerCard: WindowHostApi['registerCard']): void {
  ;(window as unknown as { __lyndrix_dashboard: WindowHostApi }).__lyndrix_dashboard = { ...hostApi, registerCard }
}

export {
  call, canDo, closeSheet, createTimer, deleteTimer, dismissNotice, Icon, openSheet, serverNow, useBusy, useCardData,
  useConnectors, useEntities, useEntity, useLink, useLinkOpen, useNotices, useTimers,
}
