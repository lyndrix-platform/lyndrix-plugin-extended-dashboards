import test from 'node:test'
import assert from 'node:assert/strict'
import { checkDocumentName, checkGitUrl, checkInterval, isUnsupported, suggestName } from '../app/ui/react/dash/manage/names'
import { gutterMarks, issuesByLine, readIssues, severityOf, sortIssues, splitIssues } from '../app/ui/react/dash/manage/issues'
import { formatBytes, relativeTime } from '../app/ui/react/dash/manage/relTime'
import { manageSearch, parseManageView, resolveAddress } from '../app/ui/react/dash/location'
import type { DocIssue } from '../app/ui/react/dash/types'

const issue = (line: number | null, code = 'type', column: number | null = 1): DocIssue => ({ path: 'p', line, column, message: 'm', code })

// ─── issues ──
test('permission_undeclared is a warning, everything else an error, an explicit level wins', () => {
  assert.equal(severityOf(issue(1, 'permission_undeclared')), 'warning')
  assert.equal(severityOf(issue(1, 'entity')), 'error')
  assert.equal(severityOf({ ...issue(1, 'entity'), level: 'warning' }), 'warning')
  assert.equal(severityOf({ ...issue(1, 'permission_undeclared'), level: 'error' }), 'error')
})

test('issues are sorted errors first, then by line and column, lineless last', () => {
  const list = [issue(9, 'permission_undeclared'), issue(null), issue(5, 'x', 7), issue(5, 'x', 2), issue(2)]
  assert.deepEqual(sortIssues(list).map((i) => [i.line, i.column]), [[2, 1], [5, 2], [5, 7], [null, 1], [9, 1]])
  const { errors, warnings } = splitIssues(list)
  assert.equal(errors.length, 4)
  assert.equal(warnings.length, 1)
})

test('lines carry the strongest severity; lineless issues and lines past the text are not marked', () => {
  const list = [issue(3, 'permission_undeclared'), issue(3, 'type'), issue(4, 'permission_undeclared'), issue(null), issue(50)]
  assert.deepEqual([...issuesByLine(list)], [[3, 'error'], [4, 'warning'], [50, 'error']])
  assert.deepEqual(gutterMarks(list, 10), [{ line: 3, severity: 'error' }, { line: 4, severity: 'warning' }])
})

test('readIssues keeps well-formed entries only', () => {
  assert.deepEqual(readIssues('x'), [])
  const read = readIssues([{ path: 'a', line: 2, column: null, message: 'm', code: 'c' }, { message: 5 }, null, { message: 'only' }])
  assert.equal(read.length, 2)
  assert.deepEqual(read[1], { path: '', line: null, column: null, message: 'only', code: '' })
})

// ─── names ──
test('document names follow the server rule', () => {
  assert.equal(checkDocumentName('haus.yaml', 'dashboard'), null)
  assert.equal(checkDocumentName('Haus_1.v2.yml', 'dashboard'), null)
  assert.equal(checkDocumentName('', 'dashboard'), 'empty')
  assert.equal(checkDocumentName('haus', 'dashboard'), 'extension')
  assert.equal(checkDocumentName('haus.txt', 'dashboard'), 'extension')
  assert.equal(checkDocumentName('-haus.yaml', 'dashboard'), 'start')
  assert.equal(checkDocumentName('.yaml', 'dashboard'), 'start')
  assert.equal(checkDocumentName('mein haus.yaml', 'dashboard'), 'chars')
  assert.equal(checkDocumentName('häus.yaml', 'dashboard'), 'chars')
  assert.equal(checkDocumentName('a/b.yaml', 'dashboard'), 'chars')
  assert.equal(checkDocumentName(`${'a'.repeat(100)}.yaml`, 'dashboard'), null)
  assert.equal(checkDocumentName(`${'a'.repeat(101)}.yaml`, 'dashboard'), 'too_long')
  assert.equal(checkDocumentName('access.yaml', 'dashboard'), 'reserved')
  assert.equal(checkDocumentName('wall.legacy.yaml', 'dashboard'), 'legacy')
  assert.equal(checkDocumentName('haus.yaml', 'dashboard', ['haus.yaml']), 'exists')
  assert.equal(checkDocumentName('access.yaml', 'access'), null)
  assert.equal(checkDocumentName('access.yaml', 'access', ['access.yaml']), 'exists')
})

test('a configuration of the old wall view is listed as no longer supported', () => {
  assert.equal(isUnsupported({ kind: 'legacy' }), true)
  assert.equal(isUnsupported({ kind: 'dashboard' }), false)
  assert.equal(isUnsupported({ kind: 'access' }), false)
})

test('a title becomes a file name proposal', () => {
  assert.equal(suggestName('Mein Haus'), 'mein-haus.yaml')
  assert.equal(suggestName('Größe & Ärger'), 'grosse-arger.yaml')
  assert.equal(suggestName('  '), '')
})

test('git urls: only https, ssh and user@host:path, no credentials', () => {
  assert.equal(checkGitUrl('https://git.example/team/dashboards.git'), null)
  assert.equal(checkGitUrl('ssh://git@git.example/team/d.git'), null)
  assert.equal(checkGitUrl('git@git.example:team/d.git'), null)
  assert.equal(checkGitUrl(''), 'required')
  assert.equal(checkGitUrl('http://git.example/x.git'), 'scheme')
  assert.equal(checkGitUrl('file:///srv/x'), 'scheme')
  assert.equal(checkGitUrl('/srv/x'), 'scheme')
  assert.equal(checkGitUrl('https://user:pw@git.example/x.git'), 'credentials')
  assert.equal(checkGitUrl('https://git.example/a b'), 'spaces')
})

test('interval is a whole number from 5 to 1440', () => {
  assert.equal(checkInterval('15'), 15)
  assert.equal(checkInterval('5'), 5)
  assert.equal(checkInterval('1440'), 1440)
  assert.equal(checkInterval('4'), null)
  assert.equal(checkInterval('1441'), null)
  assert.equal(checkInterval('1.5'), null)
  assert.equal(checkInterval(''), null)
})

// ─── addresses ──
test('?manage=1 opens the tabs, documents by default', () => {
  assert.deepEqual(resolveAddress('?manage=1', null), { kind: 'manage', view: { page: 'tab', tab: 'documents' } })
  assert.deepEqual(resolveAddress('?manage=1&tab=sources', null), { kind: 'manage', view: { page: 'tab', tab: 'sources' } })
  assert.deepEqual(resolveAddress('?manage=1&tab=access', null), { kind: 'manage', view: { page: 'tab', tab: 'access' } })
  assert.deepEqual(resolveAddress('?manage=1&tab=nonsense', null), { kind: 'manage', view: { page: 'tab', tab: 'documents' } })
})

test('?manage=1&doc= and &new=1', () => {
  assert.deepEqual(resolveAddress('?manage=1&doc=local%2Fhaus.yaml', null), { kind: 'manage', view: { page: 'editor', source: 'local', path: 'haus.yaml' } })
  assert.deepEqual(resolveAddress('?manage=1&doc=git-a/x.yml&tab=sources', null), { kind: 'manage', view: { page: 'editor', source: 'git-a', path: 'x.yml' } })
  assert.deepEqual(resolveAddress('?manage=1&new=1', null), { kind: 'manage', view: { page: 'new' } })
  // a doc without a source or a path falls back to the list
  assert.deepEqual(parseManageView(new URLSearchParams('doc=haus.yaml')).page, 'tab')
  assert.deepEqual(parseManageView(new URLSearchParams('doc=local/')).page, 'tab')
})

test('?manage=1 wins over a dashboard and does not need the list', () => {
  assert.equal(resolveAddress('?manage=1&dashboard=haus', null).kind, 'manage')
  assert.equal(resolveAddress('?legacy=1&manage=1', null).kind, 'manage')
})

test('manageSearch builds the address and keeps unrelated keys', () => {
  assert.equal(manageSearch({ page: 'tab', tab: 'documents' }), '?manage=1')
  assert.equal(manageSearch({ page: 'tab', tab: 'sources' }, '?lang=en'), '?lang=en&manage=1&tab=sources')
  assert.equal(manageSearch({ page: 'editor', source: 'local', path: 'a.yaml' }, '?manage=1&tab=sources&theme=light'), '?manage=1&theme=light&doc=local%2Fa.yaml')
  assert.equal(manageSearch({ page: 'new' }, '?dashboard=x&view=y'), '?manage=1&new=1')
  const round = manageSearch({ page: 'editor', source: 'local', path: 'a.yaml' })
  assert.deepEqual(resolveAddress(round, null), { kind: 'manage', view: { page: 'editor', source: 'local', path: 'a.yaml' } })
})

// ─── time and sizes ──
test('relative time reads naturally in German and English', () => {
  const now = 1_800_000_000
  assert.equal(relativeTime(now - 3, now, 'de'), 'jetzt')
  assert.equal(relativeTime(now - 5 * 60, now, 'de'), 'vor 5 Minuten')
  assert.equal(relativeTime(now - 60, now, 'de'), 'vor 1 Minute')
  assert.equal(relativeTime(now - 3 * 3600, now, 'de'), 'vor 3 Stunden')
  assert.equal(relativeTime(now - 86400, now, 'de'), 'gestern')
  assert.equal(relativeTime(now - 5 * 60, now, 'en'), '5 minutes ago')
  assert.equal(relativeTime(now + 2 * 3600, now, 'en'), 'in 2 hours')
  assert.equal(relativeTime(now + 20, now, 'de'), 'jetzt')
})

test('older than 30 days the date is shown', () => {
  const now = 1_800_000_000
  const text = relativeTime(now - 40 * 86400, now, 'de')
  assert.ok(/\d{4}/.test(text))
})

test('file sizes', () => {
  assert.equal(formatBytes(512, 'en'), '512 B')
  assert.equal(formatBytes(2048, 'en'), '2 KiB')
  assert.equal(formatBytes(131072, 'de'), '128 KiB')
  assert.equal(formatBytes(1536, 'de'), '1,5 KiB')
})

// ─── comparison ──
import { changedBlock } from '../app/ui/react/dash/manage/diff'

test('changedBlock finds the differing lines by trimming start and end', () => {
  assert.equal(changedBlock('a\nb', 'a\nb'), null)
  assert.deepEqual(changedBlock('a\nb\nc\nd', 'a\nX\nY\nd'), { a: { from: 2, to: 3 }, b: { from: 2, to: 3 } })
  assert.deepEqual(changedBlock('a\nb\nc', 'a\nc'), { a: { from: 2, to: 2 }, b: null })
  assert.deepEqual(changedBlock('a\nc', 'a\nb\nc'), { a: null, b: { from: 2, to: 2 } })
  assert.deepEqual(changedBlock('', 'a'), { a: { from: 1, to: 1 }, b: { from: 1, to: 1 } })
})
