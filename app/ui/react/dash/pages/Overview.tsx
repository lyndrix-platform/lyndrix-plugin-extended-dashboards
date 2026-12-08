// The overview: the dashboards the caller may see, as links. Looks like a page
// of the shell (heading, cards from the shell's `lx-card`), with its own
// loading, empty and error states.
import React from 'react'
import { useTranslation } from 'react-i18next'
import { dashApi } from '../api'
import { errorTextKey } from '../errors'
import { Icon } from '../icons'
import { isPlainClick, manageSearch, navigateSearch } from '../location'
import { preloadManage } from '../entry/loader'
import { useCanManage } from '../entry/probe'
import type { ManageView } from '../location'
import type { ListState } from '../useDashboard'
import type { DashboardSummary } from '../types'
import { useStyle } from './useStyle'

function Tile({ href, icon, title, meta, quiet }: { href: string; icon: string; title: string; meta: string; quiet?: string }) {
  return (
    <a
      className="lx-card lx-card-hover ed-tile"
      href={href}
      onClick={(event) => {
        if (!isPlainClick(event)) return
        event.preventDefault()
        navigateSearch(href)
      }}
    >
      <span className="ed-tile__ic"><Icon name={icon} size={22} /></span>
      <span className="ed-tile__text">
        <span className="ed-tile__title ed-clip">{title}</span>
        <span className="ed-tile__meta ed-clip">{meta}</span>
      </span>
      {quiet && <span className="ed-tile__quiet"><Icon name="visibility" size={14} />{quiet}</span>}
    </a>
  )
}

/** The way into the management page, shown only to users who may manage. */
function ManageLink({ view, primary, children }: { view: ManageView; primary?: boolean; children: React.ReactNode }) {
  const href = manageSearch(view, window.location.search)
  return (
    <a
      className={`lx-btn ${primary ? 'lx-btn--primary' : 'lx-btn--secondary'} ed-btn`}
      href={href}
      onPointerEnter={preloadManage}
      onFocus={preloadManage}
      onClick={(event) => {
        if (!isPlainClick(event)) return
        event.preventDefault()
        navigateSearch(href)
      }}
    >
      {children}
    </a>
  )
}

export function Overview({ list, retry }: { list: ListState; retry: () => void }) {
  useStyle()
  const { t } = useTranslation('extended_dashboards')
  const [legacy, setLegacy] = React.useState(false)
  React.useEffect(() => {
    let alive = true
    void dashApi.legacyConfigured().then((ok) => alive && setLegacy(ok))
    return () => {
      alive = false
    }
  }, [])

  const canManage = useCanManage()
  const items: DashboardSummary[] = list.items ?? []
  const loading = list.phase === 'loading' && list.items === null
  let body: React.ReactNode
  if (loading) {
    body = (
      <div className="ed-tiles" aria-hidden="true">
        {[0, 1, 2].map((i) => <div key={i} className="ed-skel__card ed-skel__tile" />)}
      </div>
    )
  } else if (list.phase === 'error' && list.items === null) {
    const forbidden = list.status === 403
    body = (
      <div className="ed-state" role="alert">
        <Icon name={forbidden ? 'lock' : 'wifi_off'} size={28} />
        <h2>{forbidden ? t('dash.overview.forbidden_title') : t('dash.overview.error_title')}</h2>
        <p>{forbidden ? t('dash.overview.forbidden_body') : t(errorTextKey(list.code, list.status))}</p>
        {!forbidden && <button type="button" className="lx-btn lx-btn--primary ed-btn" onClick={retry}>{t('dash.common.retry')}</button>}
      </div>
    )
  } else if (items.length === 0 && !legacy) {
    body = (
      <div className="ed-state">
        <Icon name="dashboard" size={28} />
        <h2>{t('dash.overview.empty_title')}</h2>
        <p>{t('dash.overview.empty_body')}</p>
        {canManage && <ManageLink view={{ page: 'new' }} primary>{t('dash.manage.docs.new')}</ManageLink>}
      </div>
    )
  } else {
    body = (
      <ul className="ed-tiles">
        {items.map((d) => (
          <li key={d.id}>
            <Tile
              href={`?dashboard=${encodeURIComponent(d.id)}`}
              icon={d.icon || 'dashboard'}
              title={d.title}
              meta={t('dash.overview.views', { count: d.views.length })}
              quiet={d.can_control ? undefined : t('dash.overview.view_only')}
            />
          </li>
        ))}
        {legacy && (
          <li>
            <Tile href="?legacy=1" icon="tv" title={t('dash.overview.legacy_title')} meta={t('dash.overview.legacy_meta')} />
          </li>
        )}
      </ul>
    )
  }

  return (
    <div className="ed-root ed-root--grid ed-overview">
      <div className="ed-overview__head">
        <h1 className="ed-overview__title">{t('dash.overview.title')}</h1>
        {canManage && <ManageLink view={{ page: 'tab', tab: 'documents' }}>{t('dash.overview.manage')}</ManageLink>}
      </div>
      {body}
    </div>
  )
}
