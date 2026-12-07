import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { DashApiError, errorFromResponse } from '../app/ui/react/dash/api'
import { conflictCurrent, isReadOnly, rejectedState, writeState } from '../app/ui/react/dash/manage/docState'
import { countErrors, issueTextKey, readIssues, severityOf } from '../app/ui/react/dash/manage/issues'
import { errorKey } from '../app/ui/react/dash/manage/ui'

// ─── level ──
test('level decides when the server sends it, the code when it does not', () => {
  assert.equal(severityOf({ code: 'type', level: 'warning' }), 'warning')
  assert.equal(severityOf({ code: 'permission_undeclared', level: 'error' }), 'error')
  assert.equal(severityOf({ code: 'permission_undeclared' }), 'warning')
  assert.equal(severityOf({ code: 'type' }), 'error')
  assert.equal(severityOf({ code: 'type', level: undefined }), 'error')
})

test('readIssues keeps a valid level and drops anything else', () => {
  const [a, b, c] = readIssues([
    { message: 'a', code: 'x', level: 'warning' },
    { message: 'b', code: 'x', level: 'fatal' },
    { message: 'c', code: 'x' },
  ])
  assert.equal(a.level, 'warning')
  assert.ok(!('level' in b))
  assert.ok(!('level' in c))
})

test('countErrors ignores warnings', () => {
  const list = readIssues([{ message: 'a', code: 'type' }, { message: 'b', code: 'type', level: 'warning' }, { message: 'c', code: 'permission_undeclared' }])
  assert.equal(countErrors(list), 1)
  assert.equal(countErrors(null), 0)
})

// ─── writable ──
test('only false is read-only; null (never checked) and a missing value let the user edit', () => {
  assert.equal(writeState(true), 'yes')
  assert.equal(writeState(false), 'no')
  assert.equal(writeState(null), 'unknown')
  assert.equal(writeState(undefined), 'unknown')
  assert.equal(isReadOnly(false), true)
  assert.equal(isReadOnly(null), false)
  assert.equal(isReadOnly(true), false)
})

// ─── 409 ──
test('the 409 body names the server revision', async () => {
  const res = new Response(JSON.stringify({ error: { code: 'conflict', message: 'x', current: { revision: 7, content_hash: 'ab'.repeat(32) } } }), { status: 409 })
  const err = await errorFromResponse(res)
  assert.equal(err.code, 'conflict')
  assert.deepEqual(conflictCurrent(err), { revision: 7, contentHash: 'ab'.repeat(32) })
})

test('conflictCurrent is null for bodies without a usable current', async () => {
  assert.equal(conflictCurrent(null), null)
  assert.equal(conflictCurrent(new DashApiError(409, 'conflict', 'x')), null)
  assert.equal(conflictCurrent({ body: { current: 'x' } }), null)
  assert.equal(conflictCurrent({ body: { current: { revision: '7' } } }), null)
  assert.equal(conflictCurrent({ body: { current: { revision: -1 } } }), null)
  assert.deepEqual(conflictCurrent({ body: { current: { revision: 0 } } }), { revision: 0, contentHash: null })
  const bare = await errorFromResponse(new Response(JSON.stringify({ error: { code: 'conflict', message: 'x' } }), { status: 409 }))
  assert.equal(conflictCurrent(bare), null)
})

// ─── rejected text ──
test('rejected state: text, unavailable, none', () => {
  const issue = readIssues([{ message: 'm', code: 'type' }])
  assert.equal(rejectedState({ error: issue, rejected_content: 'a: 1' }), 'text')
  assert.equal(rejectedState({ error: issue, rejected_content: '' }), 'text')
  assert.equal(rejectedState({ error: issue, rejected_content: null }), 'unavailable')
  assert.equal(rejectedState({ error: issue }), 'unavailable')
  assert.equal(rejectedState({ error: null }), 'none')
  assert.equal(rejectedState({ error: [], rejected_content: null }), 'none')
})

// ─── 503 source_busy ──
test('source_busy has its own text', () => {
  assert.equal(errorKey({ code: 'source_busy', status: 503 }), 'dash.manage.errors.source_busy')
  assert.equal(errorKey({ code: 'not_ready', status: 503 }), 'dash.manage.errors.not_ready')
})

// ─── issue code translations ──
// The codes are parsed out of app/model/issues.py (ISSUE_CODES) every time, so a new code
// there fails this test until both locales have a text for it, and a text for a code that no
// longer exists fails it the other way round.
const load = (lang: string) => JSON.parse(readFileSync(`locales/extended_dashboards.${lang}.json`, 'utf8')) as { dash: { manage: { issue: Record<string, string> } } }

function pythonCodes(): string[] {
  const source = readFileSync('app/model/issues.py', 'utf8')
  const block = /ISSUE_CODES\s*=\s*frozenset\(\s*\{([^}]*)\}/s.exec(source)
  if (!block) throw new Error('ISSUE_CODES not found in app/model/issues.py')
  const codes = [...block[1].matchAll(/"([a-z_]+)"/g)].map((m) => m[1])
  assert.ok(codes.length >= 20, `only ${codes.length} codes parsed`)
  return codes
}

test('every issue code of the model has a German and an English text, and no text is left over', () => {
  const codes = pythonCodes()
  for (const lang of ['de', 'en']) {
    const texts = load(lang).dash.manage.issue
    assert.deepEqual(codes.filter((c) => !(typeof texts[c] === 'string' && texts[c].trim())), [], `${lang}: codes without a text`)
    assert.deepEqual(Object.keys(texts).filter((c) => !codes.includes(c)), [], `${lang}: texts without a code`)
  }
  assert.equal(issueTextKey('entity'), 'dash.manage.issue.entity')
})
