// The card registry: which component draws which card type.
//
// Built-in cards are listed in `cards/index.ts`. The cards of a card package
// (`window.__lyndrix_plugin_<id>.cards`) arrive through `loadCardBundle`, which
// packLoader.ts calls for the packages a dashboard needs (docs/card-contract.md).
import { builtinCards } from './cards'
import schemaFor, { attributesOf } from './cards/schemas'
import type { CardDefinition } from './contract'
import { ownerOf } from './packCatalog'
import { bundleGlobalName, bundleUrl, filterRegistrations } from './packs'
import type { PackToLoad } from './packs'
import type { JSONSchema } from './types'

export type { CardDefinition, CardProps, DashboardApi } from './contract'

const definitions = new Map<string, CardDefinition>(Object.entries(builtinCards))

export function registerCard(type: string, definition: CardDefinition): void {
  if (!definition.component === !definition.element) {
    throw new Error(`card "${type}": give exactly one of component and element`)
  }
  definitions.set(type, definition)
}

export const getCard = (type: string): CardDefinition | undefined => definitions.get(type)
export const hasCard = (type: string): boolean => definitions.has(type)
/**
 * The schema of a type: the registered card's, else the server's for a package type whose bundle is not
 * here yet (so the page can already collect its entities).
 */
export const schemaOf = (type: string): JSONSchema | undefined => definitions.get(type)?.schema ?? (ownerOf(type) ? schemaFor(type) : undefined)

// ─── Card packages ───────────────────────────────────────────────────────────

const BUILTIN_TYPES: ReadonlySet<string> = new Set(Object.keys(builtinCards))
const isBuiltin = (type: string): boolean => BUILTIN_TYPES.has(type)

/** Types registered from a package's global. */
const packRegistered = new Set<string>()
const warned = new Set<string>()
function warnOnce(plugin: string, ignored: readonly string[]): void {
  if (ignored.length === 0 || warned.has(plugin)) return
  warned.add(plugin)
  console.warn(`extended-dashboards: card package "${plugin}" offers types the server did not list for it; ignored: ${ignored.join(', ')}`)
}

/**
 * Register one type of a package. The schema and the extra attributes are the server's, never the
 * bundle's: they decide which entities the page subscribes to and whether it may switch them.
 */
function registerPackType(type: string, definition: CardDefinition): void {
  registerCard(type, { ...definition, schema: schemaFor(type), attributes: attributesOf(type) })
  packRegistered.add(type)
}

const refusedOnce = new Set<string>()

/**
 * What `window.__lyndrix_dashboard.registerCard` does. It is not the way a card package brings its cards
 * (that is the package's global, read once by `loadCardBundle`), and it can never take a name that is in
 * use: a type that is registered already, a built-in type, or a type the server assigns to a package is
 * refused with one warning, whenever the call comes.
 */
export function registerFromWindow(type: string, definition: CardDefinition): void {
  if (definitions.has(type) || isBuiltin(type) || ownerOf(type) !== null) {
    if (!refusedOnce.has(type)) {
      refusedOnce.add(type)
      console.warn(`extended-dashboards: registerCard("${type}") ignored: the type is built in, registered already, or belongs to a card package`)
    }
    return
  }
  registerCard(type, definition)
}

type Exposed = { cards?: Record<string, CardDefinition> } | undefined

/**
 * Load a card package's bundle and register the types the server lists for it. Resolves with the types
 * that are registered afterwards (possibly none). Rejects when the script fails or exposes no cards.
 */
export async function loadCardBundle(pack: PackToLoad): Promise<string[]> {
  const read = () => (window as unknown as Record<string, Exposed>)[bundleGlobalName(pack.plugin)]?.cards
  if (!read()) {
    await new Promise<void>((resolve, reject) => {
      const script = document.createElement('script')
      script.src = bundleUrl(pack.plugin, pack.version)
      script.async = true
      script.onload = () => {
        script.remove()
        resolve()
      }
      script.onerror = () => {
        script.remove()
        reject(new Error(`card bundle of ${pack.plugin} did not load`))
      }
      document.head.appendChild(script)
    })
  }
  const cards = read()
  if (!cards || typeof cards !== 'object') throw new Error(`card bundle of ${pack.plugin} exposes no cards`)
  const offered = Object.keys(cards)
  const { accepted, ignored } = filterRegistrations(pack.plugin, offered, pack.types, ownerOf, isBuiltin)
  warnOnce(pack.plugin, ignored)
  for (const type of accepted) {
    try {
      registerPackType(type, cards[type])
    } catch (err) {
      console.warn(`extended-dashboards: card "${type}" of ${pack.plugin} is not a valid card`, err)
    }
  }
  return pack.types.filter((type) => packRegistered.has(type))
}
