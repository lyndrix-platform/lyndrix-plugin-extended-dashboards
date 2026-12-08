// Which entities does a card need? Read from its schema, not from code.
//
// The server cannot run card JavaScript, so a card's entities are declared in
// its schema: a string (or a list of strings) marked `x-entity`. Server and
// browser walk configuration and schema the same simple way and collect those
// fields. `control` in `x-entity` says whether the entity may be switched
// through that field; a sibling `actions` list in the same object narrows the
// actions, never widens them (docs/dashboard-format.md).
import type { JSONSchema } from './types'

export interface EntityRef {
  /** qualified id, as it stands in the config (the host qualified it) */
  id: string
  /** some field of the card lets the user switch it */
  controllable: boolean
  /** actions allowed through the card; null = everything the connector declares for the domain */
  actions: string[] | null
}

type Json = unknown
const isObject = (v: Json): v is Record<string, Json> => typeof v === 'object' && v !== null && !Array.isArray(v)

function resolveRef(root: JSONSchema, schema: JSONSchema): JSONSchema {
  let current = schema
  // A $ref chain of reasonable length; the loader forbids anything but #/$defs/<name>.
  for (let hops = 0; current.$ref && hops < 8; hops++) {
    const name = /^#\/\$defs\/(.+)$/.exec(current.$ref)?.[1]
    const target = name ? root.$defs?.[name] : undefined
    if (!target) return {}
    current = target
  }
  return current
}

const kindOf = (v: Json): 'object' | 'array' | 'string' | 'number' | 'boolean' | 'null' =>
  v === null ? 'null' : Array.isArray(v) ? 'array' : (typeof v as 'object' | 'string' | 'number' | 'boolean')

const matches = (schema: JSONSchema, v: Json): boolean => {
  if (!schema.type) return true
  const kind = kindOf(v)
  return schema.type === kind || (schema.type === 'integer' && kind === 'number')
}

function intersect(a: string[] | null, b: string[] | null): string[] | null {
  if (a === null) return b
  if (b === null) return a
  return a.filter((x) => b.includes(x))
}

/** `control` of an `x-entity` marker as an action list (null = all, [] = none). */
function controlActions(marker: JSONSchema['x-entity']): string[] | null {
  if (!marker || marker === true) return []
  const control = marker.control
  if (control === true) return null
  if (Array.isArray(control)) return control
  return []
}

/**
 * Every entity reference in `config`, in document order, without repeats. An
 * entity named in several places is controllable if any place says so, with
 * the union of the actions those places allow.
 */
export function collectEntities(config: Record<string, Json>, schema: JSONSchema): EntityRef[] {
  const found = new Map<string, EntityRef>()
  const schemaRoot = schema

  const add = (id: string, marker: JSONSchema['x-entity'], siblings: Record<string, Json> | null) => {
    let actions = controlActions(marker)
    // Sibling `actions` narrows what the schema allows.
    if (siblings && Array.isArray(siblings.actions) && siblings.actions.every((a) => typeof a === 'string')) {
      actions = intersect(actions, siblings.actions as string[])
    }
    const controllable = actions === null || actions.length > 0
    const old = found.get(id)
    if (!old) {
      found.set(id, { id, controllable, actions: controllable ? actions : [] })
    } else if (controllable) {
      old.actions = !old.controllable ? actions : old.actions === null || actions === null ? null : [...new Set([...old.actions, ...actions])]
      old.controllable = true
    }
  }

  const walk = (value: Json, raw: JSONSchema, siblings: Record<string, Json> | null) => {
    const schema = resolveRef(schemaRoot, raw)
    if (schema.oneOf) {
      for (const branch of schema.oneOf) {
        const resolved = resolveRef(schemaRoot, branch)
        if (matches(resolved, value)) walk(value, { ...resolved, 'x-entity': resolved['x-entity'] ?? schema['x-entity'] }, siblings)
      }
      return
    }
    const marker = schema['x-entity']
    if (typeof value === 'string') {
      if (marker && value) add(value, marker, siblings)
      return
    }
    if (Array.isArray(value)) {
      const items = schema.items
      if (!items) return
      for (const item of value) {
        // `x-entity` on the array means "each string in it is an entity".
        walk(item, marker && !items['x-entity'] && !items.$ref ? { ...items, 'x-entity': marker } : items, siblings)
      }
      return
    }
    if (isObject(value) && schema.properties) {
      for (const [key, child] of Object.entries(schema.properties)) {
        if (key in value) walk(value[key], child, value)
      }
    }
  }

  walk(config, schema, null)
  return [...found.values()]
}

/** Connector names (`demo` of `demo/light.kitchen`) of a list of references, in order, without repeats. */
export function connectorsOf(refs: readonly { id: string }[]): string[] {
  const out: string[] = []
  for (const { id } of refs) {
    const slash = id.indexOf('/')
    if (slash > 0 && !out.includes(id.slice(0, slash))) out.push(id.slice(0, slash))
  }
  return out
}
