import test from 'node:test'
import assert from 'node:assert/strict'
import { COLOR_MODES, dimmerCommit, hsvToRgb, keyStep, lampKelvin, lampRgb, lampStatus, lightCaps, pctFromTrack, rgbToHsv, swatchActive } from '../app/ui/react/dash/cards/room/light'
import { coverView, motionText, targetStep, tileStatus } from '../app/ui/react/dash/cards/room/devices'
import { hasMiddle, roomOf, valueSensors } from '../app/ui/react/dash/cards/room/config'

const lamp = (s: string, a: Record<string, unknown>) => ({ s, a })

test('lightCaps reads the supported colour modes', () => {
  assert.deepEqual(lightCaps(undefined), { dim: false, temp: false, color: false })
  assert.deepEqual(lightCaps(lamp('on', { supported_color_modes: ['onoff'] })), { dim: false, temp: false, color: false })
  assert.deepEqual(lightCaps(lamp('on', { supported_color_modes: ['brightness'] })), { dim: true, temp: false, color: false })
  assert.deepEqual(lightCaps(lamp('off', { supported_color_modes: ['color_temp', 'hs'] })), { dim: true, temp: true, color: true })
  for (const mode of COLOR_MODES) assert.equal(lightCaps(lamp('on', { supported_color_modes: [mode] })).color, true)
})

test('lampRgb is a colour only for an on lamp in a colour mode', () => {
  assert.deepEqual(lampRgb(lamp('on', { color_mode: 'hs', rgb_color: [10, 20, 30] })), [10, 20, 30])
  assert.deepEqual(lampRgb(lamp('on', { color_mode: 'hs', rgb_color: [-5, 300, 'x'] })), [0, 255, 0])
  assert.equal(lampRgb(lamp('off', { color_mode: 'hs', rgb_color: [10, 20, 30] })), null)
  assert.equal(lampRgb(lamp('on', { color_mode: 'color_temp', rgb_color: [10, 20, 30] })), null)
  assert.equal(lampRgb(lamp('on', { color_mode: 'hs', rgb_color: [1, 2] })), null)
  assert.equal(lampRgb(undefined), null)
})

test('white temperature: kelvin of a white lamp and the swatch tolerance', () => {
  assert.equal(lampKelvin(lamp('on', { color_mode: 'color_temp', color_temp_kelvin: 2700 })), 2700)
  assert.equal(lampKelvin(lamp('on', { color_mode: 'hs', color_temp_kelvin: 2700 })), null)
  assert.equal(lampKelvin(lamp('off', { color_mode: 'color_temp', color_temp_kelvin: 2700 })), null)
  assert.equal(swatchActive(2700, 2700), true)
  assert.equal(swatchActive(3000, 2700), true)
  assert.equal(swatchActive(3200, 2700), false)
  assert.equal(swatchActive(null, 2700), false)
})

test('colour conversions are inverse to each other and hit the primaries', () => {
  assert.deepEqual(hsvToRgb(0, 100, 100), [255, 0, 0])
  assert.deepEqual(hsvToRgb(120, 100, 100), [0, 255, 0])
  assert.deepEqual(hsvToRgb(240, 100, 100), [0, 0, 255])
  assert.deepEqual(hsvToRgb(0, 0, 100), [255, 255, 255])
  assert.deepEqual(hsvToRgb(360, 100, 100), [255, 0, 0])
  assert.deepEqual(rgbToHsv(255, 0, 0), { h: 0, s: 100, v: 100 })
  assert.deepEqual(rgbToHsv(0, 0, 0), { h: 0, s: 0, v: 0 })
  assert.deepEqual(rgbToHsv(255, 255, 255), { h: 0, s: 0, v: 100 })
  for (const [r, g, b] of [[255, 59, 48], [10, 132, 255], [191, 90, 242], [52, 199, 89]]) {
    const { h, s } = rgbToHsv(r, g, b)
    const back = hsvToRgb(h, s, 100)
    // the wheel always sends full value: the hue and saturation survive, the brightness is the lamp's
    assert.deepEqual(rgbToHsv(back[0], back[1], back[2]).h, h)
  }
})

test('the dimmer maps the finger to a percentage and commits on release', () => {
  const rect = { top: 100, bottom: 300, height: 200 }
  assert.equal(pctFromTrack(300, rect), 0)
  assert.equal(pctFromTrack(100, rect), 100)
  assert.equal(pctFromTrack(200, rect), 50)
  assert.equal(pctFromTrack(500, rect), 0)
  assert.equal(pctFromTrack(-50, rect), 100)
  assert.equal(pctFromTrack(200, { top: 0, bottom: 0, height: 0 }), 0)
  assert.deepEqual(dimmerCommit(0), { action: 'turn_off', data: {} })
  assert.deepEqual(dimmerCommit(42), { action: 'turn_on', data: { brightness_pct: 42 } })
  assert.deepEqual(dimmerCommit(140), { action: 'turn_on', data: { brightness_pct: 100 } })
  assert.equal(keyStep('ArrowUp'), 10)
  assert.equal(keyStep('ArrowLeft'), -10)
  assert.equal(keyStep('a'), 0)
})

test('lampStatus names what the lamp shows', () => {
  assert.deepEqual(lampStatus(undefined, true), { key: 'state.unavailable' })
  assert.deepEqual(lampStatus(lamp('off', {}), false), { key: 'state.off' })
  assert.deepEqual(lampStatus(lamp('on', { color_mode: 'hs', rgb_color: [1, 2, 3] }), false), { key: 'light.color' })
  assert.deepEqual(lampStatus(lamp('on', { color_mode: 'color_temp', color_temp_kelvin: 2700 }), false), { key: 'light.kelvin', kelvin: 2700 })
  assert.deepEqual(lampStatus(lamp('on', {}), false), { key: 'state.on' })
})

test('thermostat steps stay in range and on the step grid', () => {
  assert.equal(targetStep(21, 0.5, 0.5, 7, 30), 21.5)
  assert.equal(targetStep(30, 0.5, 0.5, 7, 30), 30)
  assert.equal(targetStep(7, -0.5, 0.5, 7, 30), 7)
  assert.equal(targetStep(21, 1, 1, 7, 30), 22)
  assert.equal(targetStep(20.7, 0.5, 0.5, 5, 30), 21)
})

test('cover position and words', () => {
  assert.deepEqual(coverView({ s: 'open', a: { current_position: 100 } }, false), { closedPct: 0, status: { key: 'cover.open' } })
  assert.deepEqual(coverView({ s: 'closed', a: { current_position: 0 } }, false), { closedPct: 100, status: { key: 'cover.closed' } })
  assert.deepEqual(coverView({ s: 'open', a: { current_position: 25 } }, false), { closedPct: 75, status: { key: 'cover.closed_pct', pct: 75 } })
  assert.deepEqual(coverView({ s: 'closed', a: {} }, false).closedPct, 100)
  assert.deepEqual(coverView({ s: 'open', a: {} }, false).closedPct, 0)
  assert.equal(coverView({ s: 'opening', a: { current_position: 40 } }, false).status.key, 'cover.opening')
  assert.equal(coverView({ s: 'closing', a: {} }, false).status.key, 'cover.closing')
  assert.equal(coverView(undefined, true).status.key, 'state.unavailable')
})

test('tile status and motion text', () => {
  assert.deepEqual(tileStatus(false, false, false, null), { key: 'tile.no_light' })
  assert.deepEqual(tileStatus(true, true, false, null), { key: 'state.unavailable' })
  assert.deepEqual(tileStatus(true, false, true, 60), { key: 'tile.on_pct', pct: 60 })
  assert.deepEqual(tileStatus(true, false, true, null), { key: 'state.on' })
  assert.deepEqual(tileStatus(true, false, false, 60), { key: 'state.off' })
  assert.deepEqual(motionText(-1), { key: 'sensor.clear' })
  assert.deepEqual(motionText(0), { key: 'sensor.just_now' })
  assert.deepEqual(motionText(12), { key: 'sensor.minutes_ago', count: 12 })
  assert.deepEqual(motionText(180), { key: 'sensor.hours_ago', count: 3 })
})

test('roomOf fills every list and drops entries without an entity', () => {
  const room = roomOf({
    type: 'room', id: 'bad', name: 'Bad', readonly: false, confirm: true,
    light: 'demo/light.bad_all', lights: [{ entity: 'demo/light.a', name: 'A' }, { name: 'no entity' }],
    sensors: [{ entity: 'demo/sensor.x', kind: 'motion' }, { entity: 'demo/sensor.y', kind: 'bogus' }],
    scenes: [{ entity: 'demo/scene.s', mode: 'Tag' }],
  })
  assert.equal(room.icon, 'meeting_room')
  assert.equal(room.confirm, true)
  assert.deepEqual(room.lights.map((l) => l.entity), ['demo/light.a'])
  assert.deepEqual(room.switches, [])
  assert.deepEqual(room.covers, [])
  assert.deepEqual(room.sensors.map((s) => s.kind), ['motion', 'value'])
  assert.equal(room.scenes[0].mode, 'Tag')
  assert.equal(roomOf({ type: 'room', id: 'x', readonly: false, confirm: false }).name, 'x')
})

test('the value row leads with temperature and humidity, skips duplicates, keeps four', () => {
  const room = roomOf({
    type: 'room', id: 'r', name: 'R', readonly: false, confirm: false,
    temperature: 'demo/sensor.t', humidity: 'demo/sensor.h',
    sensors: [
      { entity: 'demo/sensor.t', kind: 'temperature' }, { entity: 'demo/binary_sensor.w', kind: 'window' },
      { entity: 'demo/binary_sensor.d', kind: 'door' }, { entity: 'demo/binary_sensor.m', kind: 'motion' },
    ],
  })
  assert.deepEqual(valueSensors(room).map((s) => s.entity), ['demo/sensor.t', 'demo/sensor.h', 'demo/binary_sensor.w', 'demo/binary_sensor.d'])
  assert.equal(hasMiddle(roomOf({ type: 'room', id: 'e', name: 'E', readonly: false, confirm: false }), 0), false)
  assert.equal(hasMiddle(roomOf({ type: 'room', id: 'e', name: 'E', readonly: false, confirm: false }), 1), true)
})
