// Unsaved editor text kept in sessionStorage when the session expired, so that
// it survives the login. Keyed by source and path; storage is injected for tests.
export interface UnsavedCopy {
  text: string
  /** the base the text was written on */
  revision: number
  hash: string | null
  at: number
}

type Store = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>

const PREFIX = 'lyndrix.edash.unsaved:'
export const unsavedKey = (source: string, path: string): string => `${PREFIX}${source}/${path}`

const defaultStore = (): Store | null => {
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

export function keepUnsaved(source: string, path: string, copy: UnsavedCopy, store: Store | null = defaultStore()): void {
  try {
    store?.setItem(unsavedKey(source, path), JSON.stringify(copy))
  } catch { /* storage full or blocked: the text is still in the editor */ }
}

export function readUnsaved(source: string, path: string, store: Store | null = defaultStore()): UnsavedCopy | null {
  try {
    const raw = store?.getItem(unsavedKey(source, path))
    if (!raw) return null
    const v = JSON.parse(raw) as Partial<UnsavedCopy>
    if (typeof v.text !== 'string' || typeof v.revision !== 'number' || typeof v.at !== 'number') return null
    return { text: v.text, revision: v.revision, hash: typeof v.hash === 'string' ? v.hash : null, at: v.at }
  } catch {
    return null
  }
}

export function dropUnsaved(source: string, path: string, store: Store | null = defaultStore()): void {
  try {
    store?.removeItem(unsavedKey(source, path))
  } catch { /* nothing to do */ }
}
