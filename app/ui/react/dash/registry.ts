// The card registry: which component draws which card type.
//
// Built-in cards are listed in `cards/index.ts`. Third-party card bundles
// (`window.__lyndrix_plugin_<id>.cards`) are loaded by `loadCardBundle`; that
// function is the seam for a later phase and nothing calls it yet.
import { builtinCards } from './cards'
import type { CardDefinition } from './contract'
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
export const schemaOf = (type: string): JSONSchema | undefined => definitions.get(type)?.schema

// ─── Third-party bundles (later phase; written, not called) ──────────────────

/** `lyndrix.plugin.energy` → `__lyndrix_plugin_lyndrix_plugin_energy` */
export const bundleGlobalName = (pluginId: string): string => `__lyndrix_plugin_${pluginId.replace(/[^A-Za-z0-9]/g, '_')}`

export const bundleUrl = (pluginId: string): string => `/api/plugins/${encodeURIComponent(pluginId)}/static/ui_bundle.js`

/**
 * Load a card package's bundle and register its `cards`. Resolves with the
 * registered type names. Rejects when the script fails or exposes no cards.
 */
export async function loadCardBundle(pluginId: string): Promise<string[]> {
  const name = bundleGlobalName(pluginId)
  const read = () => (window as unknown as Record<string, { cards?: Record<string, CardDefinition> } | undefined>)[name]?.cards
  if (!read()) {
    await new Promise<void>((resolve, reject) => {
      const script = document.createElement('script')
      script.src = bundleUrl(pluginId)
      script.async = true
      script.onload = () => resolve()
      script.onerror = () => reject(new Error(`card bundle of ${pluginId} did not load`))
      document.head.appendChild(script)
    })
  }
  const cards = read()
  if (!cards) throw new Error(`card bundle of ${pluginId} exposes no cards`)
  for (const [type, definition] of Object.entries(cards)) registerCard(type, definition)
  return Object.keys(cards)
}
