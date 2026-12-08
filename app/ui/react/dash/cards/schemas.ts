// The schemas of the built-in cards. They are not bundled: the host serves them
// (`GET /cards`, see catalog.ts), so the plugin has one source for what a card's
// configuration may hold, and the bundle stays small.
//
// The card files call `schema('<type>')` and `attributesOf('<type>')` when they
// are imported, long before the catalog arrives. Both therefore return a stable
// object that `fillCatalog` fills in place once it does; the dashboard page
// renders no card before that (catalog.ts, `gateOnCatalog`).
import type { CardCatalogEntry, JSONSchema } from '../types'

const schemas = new Map<string, JSONSchema>()
const attributes = new Map<string, string[]>()

export default function schema(type: string): JSONSchema {
  let shell = schemas.get(type)
  if (!shell) {
    shell = {}
    schemas.set(type, shell)
  }
  return shell
}

/** Extra entity attributes of a card type; the array is filled when the catalog arrives. */
export function attributesOf(type: string): string[] {
  let list = attributes.get(type)
  if (!list) {
    list = []
    attributes.set(type, list)
  }
  return list
}

/** Put the catalog's schemas and attributes into the objects the card files already hold. */
export function fillCatalog(entries: readonly CardCatalogEntry[]): void {
  for (const entry of entries) {
    const shell = schema(entry.type)
    for (const key of Object.keys(shell)) delete (shell as Record<string, unknown>)[key]
    Object.assign(shell, entry.schema)
    const list = attributesOf(entry.type)
    list.splice(0, list.length, ...(entry.attributes ?? []))
  }
}
