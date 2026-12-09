import test from 'node:test'
import assert from 'node:assert/strict'
import { DashApiError, dashApi, errorFromResponse } from '../app/ui/react/dash/api'
import { connectorsWithoutAccount } from '../app/ui/react/dash/entry/AccountsHint'
import { manageSearch, parseManageView } from '../app/ui/react/dash/location'
import {
  buildAccountBody, buildTestBody, checkAccountId, checkForm, fieldOfAccountError, initialForm, parseGroups, testOutcome, withoutSecrets,
  withoutKey,
} from '../app/ui/react/dash/manage/accountForm'
import type { AccountItem, AccountSchema, ConnectorAccess } from '../app/ui/react/dash/types'

const SCHEMA: AccountSchema = {
  fields: [
    { key: 'url', label: 'Address', type: 'url', required: true },
    { key: 'token', label: 'Token', type: 'secret', required: true },
    { key: 'verify_tls', label: 'Verify TLS', type: 'bool', required: false },
    { key: 'note', label: 'Note', type: 'string', required: false },
  ],
  personal: false,
  test: true,
}
const STORED: AccountItem = {
  id: 'home', label: 'Home', scope: 'shared', default: true, groups: ['family', 'guests'],
  url: 'https://ha.example:8123', verify_tls: false, note: 'cellar', has: { token: true },
}
const SECRET = 'not-a-real-token'

// ─── the tab ──
test('the accounts tab has its own address', () => {
  assert.equal(manageSearch({ page: 'tab', tab: 'accounts' }, '?dashboard=home&lang=de'), '?lang=de&manage=1&tab=accounts')
  assert.deepEqual(parseManageView(new URLSearchParams('manage=1&tab=accounts')), { page: 'tab', tab: 'accounts' })
})

// ─── id ──
test('an account id is lowercase letters, digits, "_" and "-", at most 40, and not reserved', () => {
  for (const good of ['home', 'a', '0', 'flat-2_b', 'a'.repeat(40)]) assert.equal(checkAccountId(good), null, good)
  assert.equal(checkAccountId(''), 'empty')
  for (const bad of ['Home', '-home', '_x', 'my home', 'zu.hause', 'größe', 'a'.repeat(41), 'a/b']) assert.equal(checkAccountId(bad), 'chars', bad)
  assert.equal(checkAccountId('me'), 'reserved')
  assert.equal(checkAccountId('default'), 'reserved')
  assert.equal(checkAccountId('home', ['home']), 'exists')
})

// ─── groups ──
test('groups are split at commas and lines, trimmed, without blanks and repeats', () => {
  assert.deepEqual(parseGroups(' family, guests ,,family\n staff '), ['family', 'guests', 'staff'])
  assert.deepEqual(parseGroups('  '), [])
})

// ─── form ──
test('a new form is empty; a bool starts switched on; a secret is never prefilled', () => {
  const form = initialForm(SCHEMA)
  assert.deepEqual(form, { id: '', label: '', groups: '', default: false, values: { url: '', token: '', verify_tls: true, note: '' } })
  const edit = initialForm(SCHEMA, { ...STORED, token: SECRET })
  assert.equal(edit.values.token, '', 'even a secret the server wrongly returned is not shown')
  assert.deepEqual(edit, { id: 'home', label: 'Home', groups: 'family, guests', default: true, values: { url: 'https://ha.example:8123', token: '', verify_tls: false, note: 'cellar' } })
})

test('the body of a new account carries every entered value', () => {
  const form = { ...initialForm(SCHEMA), id: 'home', label: '  Home ', groups: 'family', default: true }
  form.values = { url: ' https://ha.example:8123 ', token: SECRET, verify_tls: true, note: '' }
  assert.deepEqual(buildAccountBody(SCHEMA, form), {
    label: 'Home', url: 'https://ha.example:8123', token: SECRET, verify_tls: true, groups: ['family'], default: true,
  })
  assert.ok(!('id' in buildAccountBody(SCHEMA, form)), 'the id is in the path')
})

test('a secret left empty is not sent, so the stored one stays', () => {
  const form = initialForm(SCHEMA, STORED)
  const body = buildAccountBody(SCHEMA, form, STORED)
  assert.ok(!('token' in body))
  assert.deepEqual(body, { label: 'Home', url: 'https://ha.example:8123', verify_tls: false, note: 'cellar', groups: ['family', 'guests'], default: true })
  form.values.token = SECRET
  assert.equal(buildAccountBody(SCHEMA, form, STORED).token, SECRET, 'an entered one replaces it')
  assert.equal(String(buildAccountBody(SCHEMA, form, STORED).token), SECRET, 'a secret is sent as typed, not trimmed')
})

test('an optional text is sent empty only to clear a stored value', () => {
  const form = initialForm(SCHEMA, STORED)
  form.values.note = ''
  assert.equal(buildAccountBody(SCHEMA, form, STORED).note, '')
  const fresh = { ...initialForm(SCHEMA), id: 'x', label: 'X' }
  assert.ok(!('note' in buildAccountBody(SCHEMA, fresh)))
})

test('the test body has the entered values, and the id of a stored account so the connector fills the rest', () => {
  const fresh = initialForm(SCHEMA)
  fresh.values = { url: 'https://ha.example', token: SECRET, verify_tls: true, note: '' }
  assert.deepEqual(buildTestBody(SCHEMA, fresh), { url: 'https://ha.example', token: SECRET, verify_tls: true })
  const edit = initialForm(SCHEMA, STORED)
  assert.deepEqual(buildTestBody(SCHEMA, edit, STORED), { id: 'home', url: 'https://ha.example:8123', verify_tls: false, note: 'cellar' })
})

test('required fields: a stored secret may stay empty when editing, a new account needs it', () => {
  const fresh = initialForm(SCHEMA)
  assert.deepEqual(checkForm(SCHEMA, fresh, undefined, []), { id: 'empty', label: 'required', url: 'required', token: 'required' })
  const edit = initialForm(SCHEMA, STORED)
  assert.deepEqual(checkForm(SCHEMA, edit, STORED, ['home']), {}, 'the own id is not "taken" when editing')
  assert.deepEqual(checkForm(SCHEMA, edit, { ...STORED, has: {} }, ['home']), { token: 'required' })
  const long = { ...edit, label: 'x'.repeat(81), groups: 'g'.repeat(129) }
  assert.deepEqual(checkForm(SCHEMA, long, STORED, []), { label: 'label_long', groups: 'group_long' })
  const many = { ...edit, groups: Array.from({ length: 65 }, (_, i) => `g${i}`).join(',') }
  assert.deepEqual(checkForm(SCHEMA, many, STORED, []), { groups: 'groups_many' })
})

test('after saving, no secret is left in the form', () => {
  const form = initialForm(SCHEMA, STORED)
  form.values.token = SECRET
  const cleared = withoutSecrets(SCHEMA, form)
  assert.ok(!JSON.stringify(cleared).includes(SECRET))
  assert.equal(cleared.values.url, 'https://ha.example:8123')
  assert.equal(form.values.token, SECRET, 'the given form is not changed')
})

// ─── errors ──
test('a refusal of the connector is shown at the field it names', async () => {
  const refuse = async (status: number, error: Record<string, unknown>) => errorFromResponse(new Response(JSON.stringify({ error }), { status }))
  assert.equal(fieldOfAccountError(await refuse(422, { code: 'invalid_url', message: 'not a URL', field: 'url' }), SCHEMA), 'url')
  assert.equal(fieldOfAccountError(await refuse(422, { code: 'required', message: 'label is required', field: 'label' }), SCHEMA), 'label')
  assert.equal(fieldOfAccountError(await refuse(422, { code: 'invalid_field', message: 'x', field: 'groups' }), SCHEMA), 'groups')
  assert.equal(fieldOfAccountError(await refuse(422, { code: 'invalid_id', message: 'x' }), SCHEMA), 'id')
  assert.equal(fieldOfAccountError(await refuse(422, { code: 'unknown_field', message: 'x', field: 'colour' }), SCHEMA), null, 'not a field of this form')
  assert.equal(fieldOfAccountError(await refuse(409, { code: 'too_many_accounts', message: 'x' }), SCHEMA), null)
  assert.equal(fieldOfAccountError(new DashApiError(403, 'forbidden', 'x'), SCHEMA), null)
})

test('a failed test is explained by its coarse code', () => {
  assert.equal(testOutcome('auth_failed'), 'auth_failed')
  assert.equal(testOutcome('unreachable'), 'unreachable')
  assert.equal(testOutcome('rate_limited'), 'rate_limited')
  assert.equal(testOutcome('not_home_assistant'), 'wrong_service')
  assert.equal(testOutcome('not_vikunja'), 'wrong_service')
  assert.equal(testOutcome('not_found'), 'other')
  assert.equal(testOutcome('error'), 'other')
})

// ─── requests to the connector plugin ──
test('requests to a connector go to its plugin base on this origin, and nowhere else', async () => {
  const calls: { url: string; init: RequestInit }[] = []
  const g = globalThis as unknown as Record<string, unknown>
  const before = { fetch: g.fetch, window: g.window, localStorage: g.localStorage }
  g.window = { setTimeout, clearTimeout }
  g.localStorage = { getItem: () => null, removeItem: () => undefined }
  g.fetch = async (url: string, init: RequestInit) => {
    calls.push({ url, init })
    return new Response(JSON.stringify({ accounts: [] }), { status: 200 })
  }
  try {
    const base = '/api/plugins/lyndrix.connector.ha'
    assert.deepEqual(await dashApi.plugin(base, '/accounts'), { accounts: [] })
    await dashApi.plugin(base, '/accounts/home', { method: 'PUT', body: { label: 'Home' } })
    assert.deepEqual(calls.map((c) => [c.init.method, c.url]), [['GET', `${base}/accounts`], ['PUT', `${base}/accounts/home`]])
    assert.equal(calls[1].init.body, '{"label":"Home"}')
    for (const bad of ['https://evil.example/api/plugins/x', '//evil.example', '/api/plugins/../auth', '/api/plugins/a/b', '/api/auth', '']) {
      await assert.rejects(dashApi.plugin(bad, '/accounts'), (err: unknown) => err instanceof DashApiError && err.code === 'invalid_base')
    }
    assert.equal(calls.length, 2, 'a refused base never reaches the network')
  } finally {
    Object.assign(g, before)
  }
})

// ─── the hint on a dashboard ──
test('the dashboard hint names the connectors without an account; the stream wins over the document', () => {
  const c = (connector: string, access: ConnectorAccess['access']): ConnectorAccess => ({ connector, access, phase: '' })
  assert.deepEqual(connectorsWithoutAccount([], [c('ha', 'missing'), c('demo', 'ok')]), ['ha'])
  assert.deepEqual(connectorsWithoutAccount([c('ha', 'ok')], [c('ha', 'missing')]), [])
  assert.deepEqual(connectorsWithoutAccount([c('ha', 'missing')], [c('ha', 'ok'), c('vikunja', 'missing')]), ['ha', 'vikunja'])
  assert.deepEqual(connectorsWithoutAccount([c('ha', 'unavailable'), c('x', 'personal_required')], []), [])
})

test('a corrected field loses its mark, the others keep theirs', () => {
  const errors = { id: 'required', url: 'required' }
  const next = withoutKey(errors, 'id')
  assert.deepEqual(next, { url: 'required' })
  assert.deepEqual(errors, { id: 'required', url: 'required' }) // the state object itself is not changed
  assert.deepEqual(withoutKey(next, 'unknown'), { url: 'required' })
})
