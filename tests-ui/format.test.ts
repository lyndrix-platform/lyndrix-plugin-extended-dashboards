import test from 'node:test'
import assert from 'node:assert/strict'
import { brightnessPercent, defaultIcon, describeState, domainOf, nameOf, supportsBrightness } from '../app/ui/react/dash/format'
import { readFileSync } from 'node:fs'

const de = JSON.parse(readFileSync('locales/extended_dashboards.de.json', 'utf8')).dash
const words = (key: string): string | undefined => key.replace(/^dash\./, '').split('.').reduce<unknown>((o, k) => (o as Record<string, unknown> | undefined)?.[k], de) as string | undefined

test('numbers keep their decimals and use the language\'s separator', () => {
  assert.deepEqual(describeState('demo/sensor.t', { s: '21.5', a: { unit_of_measurement: '°C' } }, words, 'de'), { text: '21,5', unit: '°C', tone: 'neutral', numeric: true })
  assert.equal(describeState('demo/sensor.t', { s: '1234', a: {} }, words, 'de').text, '1.234')
})

test('binary sensors read as words by device class', () => {
  assert.deepEqual(describeState('demo/binary_sensor.d', { s: 'on', a: { device_class: 'door' } }, words, 'de'), { text: 'offen', unit: null, tone: 'on', numeric: false })
  assert.deepEqual(describeState('demo/binary_sensor.d', { s: 'off', a: { device_class: 'door' } }, words, 'de'), { text: 'geschlossen', unit: null, tone: 'off', numeric: false })
  assert.equal(describeState('demo/binary_sensor.s', { s: 'on', a: { device_class: 'smoke' } }, words, 'de').tone, 'alert')
  assert.equal(describeState('demo/binary_sensor.x', { s: 'on', a: {} }, words, 'de').text, 'an')
})

test('binary sensors with a good and a bad side read in the old admin wording and tones', () => {
  const read = (cls: string | null, s: string) => {
    const r = describeState('demo/binary_sensor.x', { s, a: cls ? { device_class: cls } : {} }, words, 'de')
    return `${r.text}/${r.tone}`
  }
  assert.equal(read('problem', 'off'), 'in Ordnung/ok')
  assert.equal(read('problem', 'on'), 'Problem/alert')
  assert.equal(read('battery', 'on'), 'schwach/alert')
  assert.equal(read('battery', 'off'), 'in Ordnung/ok')
  assert.equal(read('smoke', 'off'), 'kein Rauch/ok')
  assert.equal(read('connectivity', 'on'), 'verbunden/ok')
  assert.equal(read('connectivity', 'off'), 'getrennt/alert')
  // facts without a good side keep the neutral tones
  assert.equal(read('door', 'on'), 'offen/on')
  assert.equal(read(null, 'off'), 'aus/off')
})

test("the author's device class replaces the entity's own; an unknown one reads like none", () => {
  const read = (own: string | null, override: string | undefined, s: string) => {
    const r = describeState('demo/binary_sensor.x', { s, a: own ? { device_class: own } : {} }, words, 'de', override)
    return `${r.text}/${r.tone}`
  }
  assert.equal(read(null, 'healthy', 'on'), 'in Ordnung/ok')
  assert.equal(read(null, 'healthy', 'off'), 'Problem/alert')
  assert.equal(read(null, 'problem', 'on'), 'Problem/alert')
  assert.equal(read('door', 'connectivity', 'off'), 'getrennt/alert')
  assert.equal(read('door', 'no_such_class', 'on'), 'an/on')
  assert.equal(read('door', undefined, 'on'), 'offen/on')
  assert.equal(defaultIcon('demo/binary_sensor.x', { s: 'on', a: {} }, 'window'), 'window')
})

test('unavailable, unknown and missing are shown as such', () => {
  assert.deepEqual(describeState('demo/sensor.t', { s: 'unavailable', a: {} }, words, 'de'), { text: 'nicht erreichbar', unit: null, tone: 'unavailable', numeric: false })
  assert.equal(describeState('demo/sensor.t', { s: 'unknown', a: {} }, words, 'de').text, 'unbekannt')
  assert.deepEqual(describeState('demo/sensor.t', undefined, words, 'de'), { text: '–', unit: null, tone: 'missing', numeric: false })
})

test('other states go through the word table, else raw', () => {
  assert.equal(describeState('demo/cover.c', { s: 'closed', a: {} }, words, 'de').text, 'geschlossen')
  assert.equal(describeState('demo/sensor.w', { s: 'Gelber Sack morgen', a: {} }, words, 'de').text, 'Gelber Sack morgen')
})

test('names, domains and icons', () => {
  assert.equal(domainOf('demo/light.kitchen'), 'light')
  assert.equal(domainOf('light.kitchen'), 'light')
  assert.equal(nameOf('demo/light.kitchen_ceiling', undefined), 'Kitchen ceiling')
  assert.equal(nameOf('demo/light.k', { s: 'on', a: { friendly_name: 'Küche' } }), 'Küche')
  assert.equal(defaultIcon('demo/sensor.t', { s: '1', a: { device_class: 'temperature' } }), 'thermostat')
  assert.equal(defaultIcon('demo/light.k', undefined), 'lightbulb')
})

test('brightness', () => {
  assert.equal(brightnessPercent({ s: 'on', a: { brightness: 255 } }), 100)
  assert.equal(brightnessPercent({ s: 'on', a: { brightness: 1 } }), 1)
  assert.equal(brightnessPercent({ s: 'on', a: {} }), null)
  assert.ok(supportsBrightness({ s: 'on', a: { supported_color_modes: ['color_temp'] } }))
  assert.ok(!supportsBrightness({ s: 'on', a: { supported_color_modes: ['onoff'] } }))
  assert.ok(!supportsBrightness(undefined))
})
