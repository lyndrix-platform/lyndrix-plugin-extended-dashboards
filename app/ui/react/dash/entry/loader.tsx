// The management UI is a second file (`ui_manage.js`) that the tablets on the
// wall never need. This is everything of it that the main bundle contains: the
// address of the file, the one-time load, and the loading and error states
// shown while it is fetched.
//
// The main bundle hands the chunk what it must not own twice (the API client,
// the stores, Sheet, icons …) through one global object (`expose.ts`); the
// chunk registers its root component on `window.__lyndrix_edash_manage`.
import React from 'react'
import { useTranslation } from 'react-i18next'
import { API_BASE } from '../api'
import { Icon } from '../icons'
import type { ManageView } from '../location'
import { SearchLink } from './SearchLink'
import { useStyle } from '../pages/useStyle'
import { manageChunkUrl, createOnce } from './chunkUrl'
import { useManageAccess } from './probe'
import type { ManageAccess } from './probe'
import { installShared } from './expose'

export interface ManageChunk {
  ManagePage: React.ComponentType<{ view: ManageView; access: ManageAccess | null }>
}

const CHUNK_GLOBAL = '__lyndrix_edash_manage'

// Captured while this file is evaluated: afterwards `document.currentScript` is null.
const bundleSrc: string | null = typeof document !== 'undefined' ? (document.currentScript as HTMLScriptElement | null)?.src || null : null

const chunkUrl = (): string => manageChunkUrl(bundleSrc, `${API_BASE}/static`)

function injectScript(): Promise<void> {
  return new Promise((resolve, reject) => {
    // A script tag that failed earlier must not stay: it would never run again.
    document.querySelectorAll('script[data-ed-chunk]').forEach((node) => node.remove())
    const script = document.createElement('script')
    script.src = chunkUrl()
    script.async = true
    script.dataset.edChunk = 'manage'
    script.onload = () => resolve()
    script.onerror = () => {
      script.remove()
      reject(new Error(`could not load ${script.src}`))
    }
    document.head.appendChild(script)
  })
}

const once = createOnce<ManageChunk>(
  () => {
    installShared()
    return injectScript()
  },
  () => (window as unknown as Record<string, ManageChunk | undefined>)[CHUNK_GLOBAL],
)

/** Load the management UI (once per page; a failed try can be repeated). */
export const loadManage = (): Promise<ManageChunk> => once.load()

/** Start loading ahead of a click; never throws and keeps quiet when it fails (the click shows the error state). */
export function preloadManage(): void {
  if (!once.peek()) void once.load().catch(() => undefined)
}

type State = { phase: 'loading' } | { phase: 'ready'; chunk: ManageChunk } | { phase: 'error' }

export function ManageLoader({ view }: { view: ManageView }) {
  useStyle()
  const { t } = useTranslation('extended_dashboards')
  const access = useManageAccess()
  const [attempt, setAttempt] = React.useState(0)
  const [state, setState] = React.useState<State>(() => {
    const chunk = once.peek()
    return chunk ? { phase: 'ready', chunk } : { phase: 'loading' }
  })

  React.useEffect(() => {
    if (state.phase === 'ready') return
    let alive = true
    setState({ phase: 'loading' })
    loadManage().then(
      (chunk) => alive && setState({ phase: 'ready', chunk }),
      () => alive && setState({ phase: 'error' }),
    )
    return () => {
      alive = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- a new try is the only trigger
  }, [attempt])

  if (state.phase === 'ready') return <state.chunk.ManagePage view={view} access={access} />
  return (
    <div className="ed-root ed-root--grid ed-overview">
      {state.phase === 'error' ? (
        <div className="ed-state" role="alert">
          <Icon name="wifi_off" size={28} />
          <h2>{t('dash.manage.loader.error_title')}</h2>
          <p>{t('dash.manage.loader.error_body')}</p>
          <div className="ed-state__row">
            <button type="button" className="lx-btn lx-btn--primary ed-btn" onClick={() => setAttempt((n) => n + 1)}>{t('dash.common.retry')}</button>
            <SearchLink search="?overview=1" className="lx-btn lx-btn--secondary ed-btn">{t('dash.manage.forbidden.back')}</SearchLink>
          </div>
        </div>
      ) : (
        <div className="ed-state" role="status">
          <Icon name="progress" size={28} className="ed-spin" />
          <h2>{t('dash.manage.loader.loading')}</h2>
        </div>
      )}
    </div>
  )
}
