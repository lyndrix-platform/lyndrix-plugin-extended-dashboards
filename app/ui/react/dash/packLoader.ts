// Loading card packages for the open dashboard.
//
// `GET /cards` says who owns which type and which packages are usable (packCatalog.ts); the dashboard
// document lists the types it uses. A bundle is loaded when the dashboard needs one of its types, once per
// page life; a failure is tried again only in a later round (dashboard opened, reload event). The cards of
// a package that has no definition yet draw a placeholder from `usePackStatus`.
import * as React from 'react'
import { dashApi } from './api'
import { fillCatalog } from './cards/schemas'
import { catalogEntries, catalogPacks, ownerOf, packOf, setPackCatalog } from './packCatalog'
import { cardStatus, isUsable, mayStartLoad, packsToLoad } from './packs'
import type { LoadRecord, PackCardStatus, PackToLoad } from './packs'
import { loadCardBundle } from './registry'
import type { CardsBody } from './types'

const records = new Map<string, LoadRecord>()
let round = 0
let revision = 0
const listeners = new Set<() => void>()

function bump(): void {
  revision += 1
  for (const listener of [...listeners]) listener()
}

const subscribe = (listener: () => void): (() => void) => {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

/** Changes whenever a load state or the server's package list changed. */
export const usePacksRevision = (): number => React.useSyncExternalStore(subscribe, () => revision)

/** What a card of `type` shows while it has no definition; null when the type is no package type. */
export function usePackStatus(type: string): PackCardStatus | null {
  React.useSyncExternalStore(subscribe, () => revision)
  const plugin = ownerOf(type)
  if (!plugin) return null
  const pack = packOf(plugin)
  return cardStatus(type, records.get(plugin), pack !== undefined && isUsable(pack))
}

/** Take a `GET /cards` answer: fills the schemas in place and remembers the packages. */
export function applyCatalog(body: CardsBody): void {
  fillCatalog(body.cards)
  if (setPackCatalog(body)) bump()
}

let lastFetch = 0
let fetching: Promise<void> | null = null

/** Ask `GET /cards` again (packages come and go at run time). A fetch of the last `maxAgeMs` is reused. */
export function refreshCatalog(maxAgeMs = 0): Promise<void> {
  if (fetching) return fetching
  if (Date.now() - lastFetch < maxAgeMs) return Promise.resolve()
  fetching = dashApi.cards().then(
    (body) => {
      lastFetch = Date.now()
      applyCatalog(body)
    },
    () => undefined, // the old answer stays; the page does not depend on this one
  ).finally(() => {
    fetching = null
  })
  return fetching
}

/** Note that the first answer came with the catalog gate (catalog.ts). */
export const markFetched = (): void => {
  lastFetch = Date.now()
}

/** A new round: the dashboard was opened or a reload event came. A failed bundle may be tried again. */
export const beginRound = (): number => (round += 1)

let chain: Promise<unknown> = Promise.resolve()

function start(pack: PackToLoad): void {
  records.set(pack.plugin, { kind: 'loading' })
  const attemptRound = round
  // One bundle at a time: a script's `registerCard` calls are attributed to the package being evaluated.
  chain = chain.then(() =>
    loadCardBundle(pack).then(
      (types) => {
        records.set(pack.plugin, { kind: 'loaded', types })
        bump()
      },
      (err) => {
        console.warn(`extended-dashboards: card package ${pack.plugin} could not be loaded`, err)
        records.set(pack.plugin, { kind: 'failed', round: attemptRound })
        bump()
      },
    ),
  )
}

/** Start the loads the dashboard's types need, as far as the retry rule allows. */
export function ensurePacks(cardTypes: readonly string[]): void {
  const started = packsToLoad(cardTypes, catalogEntries(), catalogPacks()).filter((pack) => mayStartLoad(records.get(pack.plugin), round))
  if (started.length === 0) return
  for (const pack of started) start(pack)
  bump()
}

/**
 * Keep the packages of the open dashboard loaded: once its types are known, and again after `tick` changes
 * (a reload event) or another dashboard opens.
 */
export function useCardPacks(dashboardId: string, cardTypes: readonly string[] | null, tick: number): void {
  const key = cardTypes === null ? null : cardTypes.join('\n')
  const types = React.useRef(cardTypes)
  types.current = cardTypes
  const first = React.useRef(true)
  React.useEffect(() => {
    if (key === null) return
    let alive = true
    beginRound()
    // The first look right after the page opened needs no second request.
    const maxAge = first.current ? 2000 : 0
    first.current = false
    void refreshCatalog(maxAge).then(() => alive && types.current && ensurePacks(types.current))
    return () => {
      alive = false
    }
  }, [dashboardId, key, tick])
}
