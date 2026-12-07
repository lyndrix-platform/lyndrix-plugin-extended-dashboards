import test from 'node:test'
import assert from 'node:assert/strict'
import catalog from '../app/cards.json'
import { collectEntities, connectorsOf } from '../app/ui/react/dash/schemaWalk'
import { buildRules } from '../app/ui/react/dash/rules'
import type { CardConfig, JSONSchema } from '../app/ui/react/dash/types'

const cards = catalog.cards as unknown as Record<string, { schema: JSONSchema }>

test('a controllable string field', () => {
  assert.deepEqual(collectEntities({ entity: 'demo/light.a' }, cards.light.schema), [{ id: 'demo/light.a', controllable: true, actions: null }])
})

test('a display-only field is not controllable', () => {
  assert.deepEqual(collectEntities({ entity: 'demo/sensor.x' }, cards.sensor.schema), [{ id: 'demo/sensor.x', controllable: false, actions: [] }])
})

test('through properties, items and $ref', () => {
  const refs = collectEntities(
    { entities: [{ entity: 'demo/sensor.a', name: 'A' }, { entity: 'demo/light.b' }], title: 'T' },
    cards.entities.schema,
  )
  assert.deepEqual(refs.map((r) => r.id), ['demo/sensor.a', 'demo/light.b'])
})

test('x-entity on an array: every string is an entity', () => {
  const schema: JSONSchema = { type: 'object', properties: { entities: { type: 'array', items: { type: 'string' }, 'x-entity': true } } }
  assert.deepEqual(collectEntities({ entities: ['a/x.1', 'a/x.2'] }, schema).map((r) => r.id), ['a/x.1', 'a/x.2'])
})

test('control with a list of actions', () => {
  const schema: JSONSchema = { type: 'object', properties: { entity: { type: 'string', 'x-entity': { control: ['select_option'] } } } }
  assert.deepEqual(collectEntities({ entity: 'a/select.m' }, schema), [{ id: 'a/select.m', controllable: true, actions: ['select_option'] }])
})

test('a sibling `actions` list narrows, never widens', () => {
  const schema: JSONSchema = {
    type: 'object',
    properties: { lights: { type: 'array', items: { $ref: '#/$defs/ref' } } },
    $defs: { ref: { type: 'object', properties: { entity: { type: 'string', 'x-entity': { control: ['turn_on', 'turn_off'] } }, actions: { type: 'array', items: { type: 'string' } } } } },
  }
  const refs = collectEntities({ lights: [{ entity: 'a/light.x', actions: ['turn_on', 'toggle'] }, { entity: 'a/light.y', actions: [] }] }, schema)
  assert.deepEqual(refs, [
    { id: 'a/light.x', controllable: true, actions: ['turn_on'] },
    { id: 'a/light.y', controllable: false, actions: [] },
  ])
})

test('oneOf: the branch that matches the value is walked', () => {
  const schema: JSONSchema = {
    type: 'object',
    properties: {
      source: { oneOf: [{ type: 'string', 'x-entity': true }, { type: 'object', properties: { entity: { type: 'string', 'x-entity': { control: true } } } }] },
    },
  }
  assert.deepEqual(collectEntities({ source: 'a/sensor.p' }, schema).map((r) => [r.id, r.controllable]), [['a/sensor.p', false]])
  assert.deepEqual(collectEntities({ source: { entity: 'a/light.q' } }, schema).map((r) => [r.id, r.controllable]), [['a/light.q', true]])
})

test('an entity named twice is controllable if one place says so', () => {
  const schema: JSONSchema = {
    type: 'object',
    properties: { show: { type: 'string', 'x-entity': true }, set: { type: 'string', 'x-entity': { control: ['turn_on'] } } },
  }
  assert.deepEqual(collectEntities({ show: 'a/light.x', set: 'a/light.x' }, schema), [{ id: 'a/light.x', controllable: true, actions: ['turn_on'] }])
})

test('fields without a value, unknown fields and a broken $ref are ignored', () => {
  const schema: JSONSchema = { type: 'object', properties: { entity: { type: 'string', 'x-entity': true }, x: { $ref: '#/$defs/missing' } } }
  assert.deepEqual(collectEntities({ x: { entity: 'a/b.c' }, other: 'a/b.d' }, schema), [])
})

test('connectors of the references', () => {
  assert.deepEqual(connectorsOf([{ id: 'demo/light.a' }, { id: 'ha/light.b' }, { id: 'demo/light.c' }, { id: 'light.d' }]), ['demo', 'ha'])
})

test('rules: controllable from the schema, readonly and confirm from the cards, readonly when the view may not switch', () => {
  const view: CardConfig[] = [
    { type: 'light', id: 'l1', readonly: false, confirm: true, entity: 'demo/light.a' },
    { type: 'light', id: 'l2', readonly: true, confirm: false, entity: 'demo/light.b' },
    { type: 'sensor', id: 's', readonly: false, confirm: false, entity: 'demo/sensor.x' },
  ]
  const rules = buildRules(view, (t) => cards[t]?.schema, true)
  assert.deepEqual(rules.get('demo/light.a'), { controllable: true, readonly: false, confirm: true, actions: null })
  assert.deepEqual(rules.get('demo/light.b'), { controllable: true, readonly: true, confirm: false, actions: null })
  assert.equal(rules.has('demo/sensor.x'), false)
  assert.equal(buildRules(view, (t) => cards[t]?.schema, false).get('demo/light.a')?.readonly, true)
})
