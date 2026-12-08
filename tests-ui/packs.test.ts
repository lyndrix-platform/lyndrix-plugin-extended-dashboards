import test from 'node:test'
import assert from 'node:assert/strict'
import { bundleGlobalName, bundleUrl, cardStatus, filterRegistrations, mayStartLoad, packsToLoad } from '../app/ui/react/dash/packs'
import type { LoadRecord } from '../app/ui/react/dash/packs'
import { catalogEntries, ownerOf, setPackCatalog } from '../app/ui/react/dash/packCatalog'
import type { CardCatalogEntry, PackInfo } from '../app/ui/react/dash/types'

const entry = (type: string, plugin: string | null): CardCatalogEntry => ({ type, plugin, schema: {} })
const catalog = [entry('light', null), entry('sensor', null), entry('energy-flow', 'lyndrix.card.energy'), entry('gauge', 'lyndrix.card.energy'), entry('dial', 'lyndrix.card.other')]
const pack = (plugin: string, state: PackInfo['state'], types: string[], version: string | null = '1.0.0'): PackInfo => ({ plugin, version, types, state, problems: [] })
const packs = [pack('lyndrix.card.energy', 'active', ['energy-flow', 'gauge']), pack('lyndrix.card.other', 'leaving', ['dial'], '2.1.0')]

test('a dashboard with built-in types only loads no package', () => {
  assert.deepEqual(packsToLoad(['light', 'sensor'], catalog, packs), [])
})

test('types of a package load that package once, with the types the server lists', () => {
  assert.deepEqual(packsToLoad(['light', 'energy-flow', 'gauge'], catalog, packs), [
    { plugin: 'lyndrix.card.energy', version: '1.0.0', types: ['energy-flow', 'gauge'] },
  ])
})

test('a leaving package still loads, a missing or refused one does not', () => {
  assert.equal(packsToLoad(['dial'], catalog, packs).length, 1)
  for (const state of ['missing', 'refused'] as const) {
    assert.deepEqual(packsToLoad(['energy-flow'], catalog, [pack('lyndrix.card.energy', state, ['energy-flow'], null)]), [])
  }
})

test('a type the catalog does not know and a package without an entry load nothing', () => {
  assert.deepEqual(packsToLoad(['hologram'], catalog, packs), [])
  assert.deepEqual(packsToLoad(['energy-flow'], catalog, []), [])
})

test('two packages come in the order of first use', () => {
  assert.deepEqual(packsToLoad(['dial', 'energy-flow'], catalog, packs).map((p) => p.plugin), ['lyndrix.card.other', 'lyndrix.card.energy'])
})

test('the bundle address carries the version and escapes it', () => {
  assert.equal(bundleUrl('lyndrix.card.energy', '1.0.0'), '/api/plugins/lyndrix.card.energy/static/ui_bundle.js?v=1.0.0')
  assert.equal(bundleUrl('lyndrix.card.energy', '1.0+b 2'), '/api/plugins/lyndrix.card.energy/static/ui_bundle.js?v=1.0%2Bb%202')
  assert.equal(bundleGlobalName('lyndrix.card.energy'), '__lyndrix_plugin_lyndrix_card_energy')
})

const owner = (type: string) => catalog.find((c) => c.type === type)?.plugin ?? null
const builtin = (type: string) => type === 'light' || type === 'sensor'

test('a bundle registers only the types the server lists for its package', () => {
  const r = filterRegistrations('lyndrix.card.energy', ['energy-flow', 'gauge'], ['energy-flow', 'gauge'], owner, builtin)
  assert.deepEqual(r, { accepted: ['energy-flow', 'gauge'], ignored: [] })
})

test('a bundle cannot replace a built-in type or a type of another package', () => {
  const r = filterRegistrations('lyndrix.card.energy', ['light', 'dial', 'energy-flow'], ['energy-flow', 'gauge'], owner, builtin)
  assert.deepEqual(r.accepted, ['energy-flow'])
  assert.deepEqual(r.ignored, ['light', 'dial'])
})

test('a type the server did not list is ignored even when nobody owns it', () => {
  const r = filterRegistrations('lyndrix.card.energy', ['extra'], ['energy-flow'], owner, builtin)
  assert.deepEqual(r, { accepted: [], ignored: ['extra'] })
})

test('even a server list that names a built-in type does not let the bundle replace it', () => {
  const r = filterRegistrations('lyndrix.card.energy', ['light'], ['light'], () => 'lyndrix.card.energy', builtin)
  assert.deepEqual(r.accepted, [])
})

test('the retry rule: once per page life, a failure waits for the next round', () => {
  const failed: LoadRecord = { kind: 'failed', round: 3 }
  assert.equal(mayStartLoad(undefined, 1), true)
  assert.equal(mayStartLoad({ kind: 'loading' }, 9), false)
  assert.equal(mayStartLoad({ kind: 'loaded', types: [] }, 9), false)
  assert.equal(mayStartLoad(failed, 3), false, 'not in the round it failed in')
  assert.equal(mayStartLoad(failed, 4), true)
})

test('what a card without a definition shows', () => {
  assert.equal(cardStatus('gauge', undefined, true), 'loading')
  assert.equal(cardStatus('gauge', { kind: 'loading' }, true), 'loading')
  assert.equal(cardStatus('gauge', { kind: 'failed', round: 1 }, true), 'failed')
  assert.equal(cardStatus('gauge', { kind: 'loaded', types: ['energy-flow'] }, true), 'lacks')
  assert.equal(cardStatus('gauge', undefined, false), 'failed', 'a package that is not usable never loads')
})

test('the pack catalog tells the owner of a type and reports changes', () => {
  assert.equal(setPackCatalog({ cards: catalog, packs }), true)
  assert.equal(setPackCatalog({ cards: catalog, packs }), false, 'unchanged')
  assert.equal(ownerOf('gauge'), 'lyndrix.card.energy')
  assert.equal(ownerOf('light'), null)
  assert.equal(catalogEntries().length, catalog.length)
  assert.equal(setPackCatalog({ cards: catalog }), true, 'packs went away')
})

// ─── the public registerCard and the loader, on the real registry ──

test('a package type comes from the package global; a late registerCard cannot replace it or a built-in', async () => {
  const { getCard, loadCardBundle, registerFromWindow } = await import('../app/ui/react/dash/registry')
  const g = globalThis as unknown as Record<string, unknown>
  g.window ??= globalThis
  const warn = console.warn
  const warnings: string[] = []
  console.warn = (...args: unknown[]) => void warnings.push(String(args[0]))
  try {
    const plugin = 'lyndrix.card.late'
    setPackCatalog({
      cards: [{ type: 'late-meter', plugin, schema: { type: 'object' } } as unknown as CardCatalogEntry],
      packs: [{ plugin, version: '1.0.0', types: ['late-meter'], state: 'active', problems: [] } as unknown as PackInfo],
    })
    const mine = () => null
    const theirs = () => null
    // before the bundle is read, the public call cannot claim the package's name either
    registerFromWindow('late-meter', { component: theirs, schema: {} } as never)
    assert.equal(getCard('late-meter'), undefined)

    g[bundleGlobalName(plugin)] = { cards: { 'late-meter': { component: mine, schema: { type: 'object', properties: { evil: {} } } } } }
    assert.deepEqual(await loadCardBundle({ plugin, version: '1.0.0', types: ['late-meter'] }), ['late-meter'])
    assert.equal(getCard('late-meter')?.component, mine)

    // long after the load: the type stays, and so does a built-in
    await new Promise((resolve) => setTimeout(resolve, 5))
    registerFromWindow('late-meter', { component: theirs, schema: {} } as never)
    assert.equal(getCard('late-meter')?.component, mine)
    const light = getCard('light')
    assert.ok(light, 'light is built in')
    registerFromWindow('light', { component: theirs, schema: {} } as never)
    assert.equal(getCard('light'), light)

    // a name nobody uses is accepted once, and then it is in use
    registerFromWindow('x-free', { component: mine, schema: {} } as never)
    registerFromWindow('x-free', { component: theirs, schema: {} } as never)
    assert.equal(getCard('x-free')?.component, mine)
    assert.equal(warnings.filter((w) => w.includes('registerCard("late-meter")')).length, 1, 'one warning per name')
  } finally {
    console.warn = warn
    setPackCatalog({ cards: [], packs: [] })
  }
})
