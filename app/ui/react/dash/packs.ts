// Card packages: the pure decisions around loading a package's bundle.
//
// A card package is a plugin of its own that brings card types (docs/card-contract.md). The server
// (`GET /cards`) says which package owns which type and in which state the package is; the browser
// loads a package's bundle only when the open dashboard uses one of its types. Nothing here touches
// the window or React, so the rules are unit-tested (tests-ui/packs.test.ts).
import type { CardCatalogEntry, PackInfo } from './types'

/** `lyndrix.card.energy` → `__lyndrix_plugin_lyndrix_card_energy` */
export const bundleGlobalName = (pluginId: string): string => `__lyndrix_plugin_${pluginId.replace(/[^A-Za-z0-9]/g, '_')}`

/** The bundle's address; `?v=<version>` makes a new version of the package load fresh. */
export const bundleUrl = (pluginId: string, version: string): string =>
  `/api/plugins/${encodeURIComponent(pluginId)}/static/ui_bundle.js?v=${encodeURIComponent(version)}`

/** The package states whose types are valid right now (`leaving`: still for up to 60 s). */
export const isUsable = (pack: PackInfo): boolean => (pack.state === 'active' || pack.state === 'leaving') && typeof pack.version === 'string' && pack.version !== ''

export interface PackToLoad {
  plugin: string
  version: string
  /** every type the server lists for the package: the only ones the bundle may register */
  types: string[]
}

/**
 * The packages whose bundle the dashboard needs: owners of its card types that are usable.
 * Built-in types (no `plugin`) and unknown types never ask for a bundle. In first-use order.
 */
export function packsToLoad(cardTypes: readonly string[], catalog: readonly Pick<CardCatalogEntry, 'type' | 'plugin'>[], packs: readonly PackInfo[]): PackToLoad[] {
  const owner = new Map(catalog.map((entry) => [entry.type, entry.plugin ?? null]))
  const wanted: string[] = []
  for (const type of cardTypes) {
    const plugin = owner.get(type)
    if (plugin && !wanted.includes(plugin)) wanted.push(plugin)
  }
  const result: PackToLoad[] = []
  for (const plugin of wanted) {
    const pack = packs.find((p) => p.plugin === plugin && isUsable(p))
    if (pack) result.push({ plugin, version: pack.version as string, types: [...pack.types] })
  }
  return result
}

export interface Registration {
  accepted: string[]
  /** offered by the bundle but not allowed: not listed for this package, built in, or owned by another */
  ignored: string[]
}

/**
 * Which of the types a bundle offers may be registered. Only types the server lists for this very
 * package: a bundle cannot replace a built-in card or another package's card, and it cannot add types
 * the server never validated.
 */
export function filterRegistrations(
  plugin: string,
  offered: readonly string[],
  serverTypes: readonly string[],
  ownerOf: (type: string) => string | null | undefined,
  isBuiltin: (type: string) => boolean,
): Registration {
  const listed = new Set(serverTypes)
  const accepted: string[] = []
  const ignored: string[] = []
  for (const type of offered) {
    if (listed.has(type) && ownerOf(type) === plugin && !isBuiltin(type)) accepted.push(type)
    else ignored.push(type)
  }
  return { accepted, ignored }
}

/** What the page knows of one package's bundle. */
export type LoadRecord =
  | { kind: 'loading' }
  | { kind: 'loaded'; types: string[] }
  /** `round` is the round (dashboard open or reload event) in which it failed */
  | { kind: 'failed'; round: number }

/**
 * May a load start? Once per page life; a failure waits for the next round (another dashboard opened or a
 * reload event), so a broken bundle is never retried in a loop.
 */
export function mayStartLoad(record: LoadRecord | undefined, round: number): boolean {
  if (!record) return true
  return record.kind === 'failed' && round > record.round
}

export type PackCardStatus = 'loading' | 'failed' | 'lacks'

/**
 * What a card of a package type shows while it has no definition. `usable`: the server lists its package
 * as active or leaving.
 */
export function cardStatus(type: string, record: LoadRecord | undefined, usable: boolean): PackCardStatus {
  if (!record) return usable ? 'loading' : 'failed'
  if (record.kind === 'loading') return 'loading'
  if (record.kind === 'failed') return 'failed'
  return record.types.includes(type) ? 'loading' : 'lacks'
}
