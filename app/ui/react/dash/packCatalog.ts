// What the last `GET /cards` said about card packages: which package owns a type and the packages'
// states. Kept apart from the registry and the loader so both can read it without importing each other.
import type { CardCatalogEntry, CardsBody, PackInfo } from './types'

let entries: readonly CardCatalogEntry[] = []
let packs: readonly PackInfo[] = []
let owners = new Map<string, string>()
let fingerprint = ''

/** Take the server's answer. Returns true when anything about packages changed. */
export function setPackCatalog(body: Pick<CardsBody, 'cards'> & Partial<Pick<CardsBody, 'packs'>>): boolean {
  entries = body.cards
  packs = body.packs ?? []
  owners = new Map(body.cards.flatMap((c) => (c.plugin ? [[c.type, c.plugin] as [string, string]] : [])))
  const next = JSON.stringify([[...owners], packs])
  const changed = next !== fingerprint
  fingerprint = next
  return changed
}

export const catalogEntries = (): readonly CardCatalogEntry[] => entries
export const catalogPacks = (): readonly PackInfo[] => packs
/** The package that owns a type according to the server; null for built-in and unknown types. */
export const ownerOf = (type: string): string | null => owners.get(type) ?? null
export const packOf = (plugin: string): PackInfo | undefined => packs.find((p) => p.plugin === plugin)
