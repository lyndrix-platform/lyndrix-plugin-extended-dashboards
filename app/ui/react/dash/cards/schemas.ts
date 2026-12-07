// The schemas of the built-in cards, from the one source the server reads too.
import catalog from '../../../../cards.json'
import type { JSONSchema } from '../types'

const cards = catalog.cards as unknown as Record<string, { schema: JSONSchema; attributes?: string[] }>

export default function schema(type: string): JSONSchema {
  return cards[type].schema
}

export const attributesOf = (type: string): string[] | undefined => cards[type].attributes
