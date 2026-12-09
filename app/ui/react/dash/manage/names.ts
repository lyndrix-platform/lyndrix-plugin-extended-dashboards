// Names of new documents and sources, checked the way the server does
// (app/model/sources.py: DOCUMENT_NAME_RE, SLUG_RE) so a mistake is shown
// next to the field and not after a round trip. The server stays the judge.

export const ACCESS_FILE = 'access.yaml'
/** The configuration of the old wall view (removed in 0.6.0); the server refuses to write such a file. */
const LEGACY_NAMES = ['wall.legacy.yaml']

const DOCUMENT_NAME = /^[A-Za-z0-9][A-Za-z0-9._-]{0,99}\.(?:yaml|yml)$/

export type NameProblem = 'empty' | 'extension' | 'start' | 'chars' | 'too_long' | 'reserved' | 'legacy' | 'exists'

/**
 * `null` when `name` is acceptable for a document of `kind`. `taken` lists the
 * file names that already exist in the chosen source.
 */
export function checkDocumentName(name: string, kind: 'dashboard' | 'access', taken: readonly string[] = []): NameProblem | null {
  if (kind === 'access') return name === ACCESS_FILE ? (taken.includes(name) ? 'exists' : null) : 'reserved'
  if (!name) return 'empty'
  if (name === ACCESS_FILE) return 'reserved'
  if (LEGACY_NAMES.includes(name) || name.endsWith('.legacy.yaml') || name.endsWith('.legacy.yml')) return 'legacy'
  const ext = /\.(?:yaml|yml)$/.exec(name)
  if (!ext) return 'extension'
  const stem = name.slice(0, ext.index)
  if (!/^[A-Za-z0-9]/.test(stem)) return 'start'
  if (stem.length > 100) return 'too_long'
  if (!DOCUMENT_NAME.test(name)) return 'chars'
  if (taken.includes(name)) return 'exists'
  return null
}

const SOURCE_SLUG = /^[a-z0-9][a-z0-9_-]{0,47}$/
export const isSourceName = (name: string): boolean => SOURCE_SLUG.test(name)

/** A file name proposal from a dashboard title ("Mein Haus" -> "mein-haus.yaml"). */
export function suggestName(title: string): string {
  const slug = title
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/ß/g, 'ss')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 48)
  return slug ? `${slug}.yaml` : ''
}

// ── Cheap client-side checks for a source's configuration ──────────────────

export type UrlProblem = 'required' | 'scheme' | 'credentials' | 'spaces'

/** https://, ssh:// or user@host:path, nothing more; the server checks the rest. */
export function checkGitUrl(url: string): UrlProblem | null {
  if (!url.trim()) return 'required'
  if (/\s/.test(url)) return 'spaces'
  if (/^https:\/\/[^/@]*@/.test(url) || /^https:\/\/[^/]*:[^/]*@/.test(url)) return 'credentials'
  if (/^(https:\/\/|ssh:\/\/)\S+/.test(url) || /^[A-Za-z0-9_][A-Za-z0-9_.-]*@[A-Za-z0-9][A-Za-z0-9.-]*:\S+$/.test(url)) return null
  return 'scheme'
}

export const MIN_INTERVAL = 5
export const MAX_INTERVAL = 1440
export const DEFAULT_INTERVAL = 15

export function checkInterval(raw: string): number | null {
  if (!/^\d+$/.test(raw.trim())) return null
  const value = Number(raw)
  return value >= MIN_INTERVAL && value <= MAX_INTERVAL ? value : null
}

/**
 * A document the plugin no longer supports: a configuration of the old wall
 * view (kind `legacy`). It is listed so that it can be looked at and deleted;
 * nothing reads it any more.
 */
export const isUnsupported = (doc: { kind: string }): boolean => doc.kind === 'legacy'
