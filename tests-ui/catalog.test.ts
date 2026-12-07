import test from 'node:test'
import assert from 'node:assert/strict'
import catalog from '../app/cards.json'
import schema, { attributesOf, fillCatalog } from '../app/ui/react/dash/cards/schemas'
import { gateOnCatalog } from '../app/ui/react/dash/catalog'
import { collectEntities } from '../app/ui/react/dash/schemaWalk'
import type { DocState } from '../app/ui/react/dash/useDashboard'
import type { CardCatalogEntry, JSONSchema } from '../app/ui/react/dash/types'
import type { CatalogState } from '../app/ui/react/dash/catalog'

// The shape of `GET /cards`: a list, built from the same cards.json.
const raw = catalog.cards as unknown as Record<string, { title?: string; description?: string; schema: JSONSchema; attributes?: string[] }>
const served: CardCatalogEntry[] = Object.entries(raw).map(([type, card]) => ({ type, title: card.title, description: card.description, schema: card.schema, attributes: card.attributes ?? [] }))

// A card file asks for its schema when it is imported, before the catalog is there.
const early = Object.fromEntries(Object.keys(raw).map((type) => [type, { schema: schema(type), attributes: attributesOf(type) }]))

test('before the catalog arrives a schema is an empty, stable object', () => {
  assert.deepEqual(early.light.schema, {})
  assert.equal(schema('light'), early.light.schema)
})

test('the runtime catalog fills the same objects in place and equals cards.json', () => {
  fillCatalog(served)
  for (const [type, card] of Object.entries(raw)) {
    assert.equal(schema(type), early[type].schema, `${type}: same object`)
    assert.deepEqual(schema(type), card.schema, `${type}: same schema`)
    assert.deepEqual(attributesOf(type), card.attributes ?? [], `${type}: same attributes`)
  }
})

test('the entities found through the runtime schemas are the ones found through cards.json', () => {
  const configs: Record<string, Record<string, unknown>> = {
    light: { entity: 'demo/light.a' },
    sensor: { entity: 'demo/sensor.x' },
    entities: { entities: [{ entity: 'demo/sensor.a' }, { entity: 'demo/light.b' }] },
    'mode-select': { entity: 'demo/select.m', modes: [{ id: 'night', entity: 'demo/input_boolean.n' }] },
    room: { entity: 'demo/light.r', covers: [{ entity: 'demo/cover.c' }] },
  }
  for (const [type, config] of Object.entries(configs)) {
    assert.deepEqual(collectEntities(config, schema(type)), collectEntities(config, raw[type].schema), type)
  }
  assert.ok(collectEntities(configs.light, schema('light')).length === 1)
})

test('the page waits for the catalog: loading, then its failure, then the document', () => {
  const ready = { phase: 'ready', data: {}, offline: false } as unknown as DocState
  const gate = (doc: DocState, cat: CatalogState) => gateOnCatalog(doc, cat)
  assert.deepEqual(gate(ready, { phase: 'loading' }), { phase: 'loading' })
  assert.deepEqual(gate(ready, { phase: 'offline' }), { phase: 'offline' })
  assert.deepEqual(gate(ready, { phase: 'error', status: 403, code: 'forbidden' }), { phase: 'error', status: 403, code: 'forbidden' })
  assert.equal(gate(ready, { phase: 'ready' }), ready)
  // a document that is not ready keeps its own state
  const failed: DocState = { phase: 'error', status: 404, code: 'dashboard_not_found' }
  assert.equal(gate(failed, { phase: 'loading' }), failed)
})
