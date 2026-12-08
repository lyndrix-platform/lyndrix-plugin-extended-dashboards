// Where the management chunk lives and how it is loaded exactly once. Pure, so
// the rules are testable in Node (no DOM here).

export const BUNDLE_FILE = 'ui_bundle.js'
export const CHUNK_FILE = 'ui_manage.js'

/**
 * The address of the management chunk: the address this bundle was loaded from
 * with the file name swapped, so the folder and the `?v=<version>` cache buster
 * stay as the shell wrote them. `bundleSrc` is `document.currentScript.src`
 * captured while the bundle was evaluated. Without it (the bundle was not
 * started from a script tag) the plugin's static route is used, without a version.
 */
export function manageChunkUrl(bundleSrc: string | null | undefined, staticBase: string): string {
  if (bundleSrc) {
    const at = bundleSrc.search(/[?#]/)
    const path = at === -1 ? bundleSrc : bundleSrc.slice(0, at)
    const rest = at === -1 ? '' : bundleSrc.slice(at)
    if (path.endsWith(`/${BUNDLE_FILE}`)) return `${path.slice(0, -BUNDLE_FILE.length)}${CHUNK_FILE}${rest}`
  }
  return `${staticBase}/${CHUNK_FILE}`
}

/**
 * Load something once. `inject` adds the script and settles when it ran (it
 * removes a failed tag itself), `read` returns what the script registered.
 * A success is kept; a failure is forgotten, so the next call tries again.
 */
export function createOnce<T>(inject: () => Promise<void>, read: () => T | undefined): { load: () => Promise<T>; peek: () => T | undefined } {
  let pending: Promise<T> | null = null
  return {
    load: () => {
      if (!pending) {
        const attempt: Promise<T> = inject().then(() => {
          const value = read()
          if (value === undefined) throw new Error('the management chunk did not register itself')
          return value
        })
        pending = attempt
        attempt.catch(() => {
          if (pending === attempt) pending = null
        })
      }
      return pending
    },
    peek: read,
  }
}
