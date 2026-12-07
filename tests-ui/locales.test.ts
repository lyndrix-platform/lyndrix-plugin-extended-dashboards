import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const load = (lang: string) => JSON.parse(readFileSync(`locales/extended_dashboards.${lang}.json`, 'utf8')) as Record<string, unknown>

function keys(value: unknown, prefix = ''): string[] {
  if (typeof value !== 'object' || value === null) return [prefix]
  return Object.entries(value).flatMap(([k, v]) => keys(v, prefix ? `${prefix}.${k}` : k))
}

test('de and en have the same keys, in the whole file and under `dash`', () => {
  const de = keys(load('de')).sort()
  const en = keys(load('en')).sort()
  assert.deepEqual(de.filter((k) => !en.includes(k)), [], 'only in de')
  assert.deepEqual(en.filter((k) => !de.includes(k)), [], 'only in en')
})

test('the dash block exists and no text is empty', () => {
  for (const lang of ['de', 'en']) {
    const dash = load(lang).dash as Record<string, unknown>
    assert.ok(dash, lang)
    const flat = keys(dash)
    assert.ok(flat.length > 100)
    const walk = (v: unknown, path: string) => {
      if (typeof v === 'string') assert.ok(v.trim(), `${lang} ${path} is empty`)
      else if (v && typeof v === 'object') for (const [k, c] of Object.entries(v)) walk(c, `${path}.${k}`)
    }
    walk(dash, 'dash')
  }
})

test('placeholders agree between de and en', () => {
  const de = load('de').dash as Record<string, unknown>
  const en = load('en').dash as Record<string, unknown>
  const holders = (s: string) => (s.match(/\{\{\w+\}\}/g) ?? []).sort().join(',')
  const walk = (a: unknown, b: unknown, path: string) => {
    if (typeof a === 'string' && typeof b === 'string') assert.equal(holders(a), holders(b), path)
    else if (a && b && typeof a === 'object' && typeof b === 'object') for (const k of Object.keys(a)) walk((a as Record<string, unknown>)[k], (b as Record<string, unknown>)[k], `${path}.${k}`)
  }
  walk(de, en, 'dash')
})

test('German keeps real umlauts and avoids the banned phrasing', () => {
  const text = JSON.stringify(load('de').dash)
  assert.ok(/[äöüß]/.test(text))
  assert.ok(!/erfolgreich/i.test(text))
  assert.ok(!/!/.test(text))
})

test('German addresses the user with "du": no Sie/Ihr/Ihnen anywhere', () => {
  const walk = (v: unknown, path: string) => {
    if (typeof v === 'string') assert.ok(!/\b(Sie|Ihr|Ihre|Ihren|Ihrem|Ihrer|Ihres|Ihnen)\b/.test(v), `${path} uses the formal address: ${v}`)
    else if (v && typeof v === 'object') for (const [k, c] of Object.entries(v)) walk(c, `${path}.${k}`)
  }
  walk(load('de'), 'de')
})
