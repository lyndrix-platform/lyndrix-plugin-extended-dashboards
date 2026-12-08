import test from 'node:test'
import assert from 'node:assert/strict'
import { buildStates, mapElementEvent } from '../app/ui/react/dash/elementBridge'
import { bundleGlobalName, bundleUrl } from '../app/ui/react/dash/packs'

test('hass-more-info', () => {
  assert.deepEqual(mapElementEvent('hass-more-info', { entityId: 'demo/light.a' }), { kind: 'more-info', entityId: 'demo/light.a' })
  assert.equal(mapElementEvent('hass-more-info', {}), null)
})

test('hass-navigate and show-toast', () => {
  assert.deepEqual(mapElementEvent('hass-navigate', { path: '?dashboard=x' }), { kind: 'navigate', path: '?dashboard=x' })
  assert.deepEqual(mapElementEvent('show-toast', { message: 'Hallo' }), { kind: 'toast', text: 'Hallo' })
})

test('haptic and unknown events do nothing', () => {
  assert.equal(mapElementEvent('haptic', 'light'), null)
  assert.equal(mapElementEvent('something-else', {}), null)
})

test('hass-action: more-info, toggle, call-service with a target', () => {
  assert.deepEqual(mapElementEvent('hass-action', { config: { entity: 'demo/light.a', tap_action: { action: 'more-info' } }, action: 'tap' }), { kind: 'more-info', entityId: 'demo/light.a' })
  assert.deepEqual(mapElementEvent('hass-action', { config: { entity: 'demo/light.a', hold_action: { action: 'toggle' } }, action: 'hold' }), { kind: 'call', entity: 'demo/light.a', action: 'toggle', data: {} })
  assert.deepEqual(
    mapElementEvent('hass-action', { config: { tap_action: { action: 'call-service', service: 'light.turn_on', target: { entity_id: 'demo/light.b' }, data: { brightness_pct: 30 } } } }),
    { kind: 'call', entity: 'demo/light.b', action: 'turn_on', data: { brightness_pct: 30 } },
  )
})

test('hass-action: "url" and "none" are ignored', () => {
  assert.equal(mapElementEvent('hass-action', { config: { tap_action: { action: 'url', url_path: 'https://example.invalid' } } }), null)
  assert.equal(mapElementEvent('hass-action', { config: { tap_action: { action: 'none' } } }), null)
})

test('states hold only the card\'s entities that exist', () => {
  const store: Record<string, { s: string; a: Record<string, unknown> }> = { 'demo/light.a': { s: 'on', a: {} } }
  assert.deepEqual(buildStates(['demo/light.a', 'demo/light.missing'], (id) => store[id]), { 'demo/light.a': { s: 'on', a: {} } })
})

test('card bundle global and url', () => {
  assert.equal(bundleGlobalName('lyndrix.plugin.energy-flow'), '__lyndrix_plugin_lyndrix_plugin_energy_flow')
  assert.equal(bundleUrl('lyndrix.plugin.energy', '1.2.0'), '/api/plugins/lyndrix.plugin.energy/static/ui_bundle.js?v=1.2.0')
})
