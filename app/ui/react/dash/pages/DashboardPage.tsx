// The dashboard page: chrome (back link, title, view tabs, connection
// indicator, fullscreen), the layout of the open view, the stream, and every
// state around them (loading, not found, forbidden, offline, empty view,
// live data not available).
import React from 'react'
import { useTranslation } from 'react-i18next'
import { DashboardContext } from '../context'
import type { Skin } from '../context'
import type { DashboardApi } from '../contract'
import { gateOnCatalog, useCatalog } from '../catalog'
import { Icon } from '../icons'
import { GridLayout } from '../layout/Grid'
import { StageLayout } from '../layout/Stage'
import { arrange } from '../layout/place'
import { isPlainClick, navigateSearch, patchSearch } from '../location'
import { AccountsHint } from '../entry/AccountsHint'
import { EditButton } from '../entry/EditButton'
import { schemaOf } from '../registry'
import { useCardPacks, usePacksRevision } from '../packLoader'
import { buildRules } from '../rules'
import { setSession } from '../session'
import { streamNoteKey, errorTextKey } from '../errors'
import { useLink } from '../store'
import { ViewStream } from '../stream'
import { resetOverlays } from '../uiState'
import { Overlays } from '../ui/Overlays'
import { formatWait } from '../backoff'
import { useDashboardDoc } from '../useDashboard'
import type { CardConfig, DashboardResponse, ViewDoc } from '../types'
import { FullTools, LinkBadge } from './FullTools'
import { useStyle } from './useStyle'

const OVERVIEW = '?overview=1'

/** The view the address names, else the dashboard's default, else the first. */
export function pickView(data: DashboardResponse, wanted: string | null): ViewDoc | null {
  const views = data.dashboard.views
  return views.find((v) => v.id === wanted) ?? views.find((v) => v.id === data.default_view) ?? views[0] ?? null
}

function Skeleton() {
  return (
    <div className="ed-skel" aria-hidden="true">
      <div className="ed-skel__bar" />
      <div className="ed-skel__grid">
        {Array.from({ length: 6 }, (_, i) => <div key={i} className="ed-skel__card" />)}
      </div>
    </div>
  )
}

function StateBlock({ icon, title, body, children }: { icon: string; title: string; body?: string; children?: React.ReactNode }) {
  return (
    <div className="ed-state" role="status">
      <Icon name={icon} size={28} />
      <h2>{title}</h2>
      {body && <p>{body}</p>}
      {children}
    </div>
  )
}

/** "Keeps trying" and when the next try is, refreshed every 10 s (a wall tablet should not redraw every second). */
function RetryNote({ nextAt }: { nextAt: number | undefined }) {
  const { t } = useTranslation('extended_dashboards')
  const [now, setNow] = React.useState(() => Date.now())
  React.useEffect(() => {
    setNow(Date.now())
    if (nextAt === undefined) return
    const interval = setInterval(() => setNow(Date.now()), 10_000)
    return () => clearInterval(interval)
  }, [nextAt])
  if (nextAt === undefined) return null
  const left = nextAt - now
  return (
    <p className="ed-retrynote">
      {t('dash.page.keeps_trying')} {left > 1000 ? t('dash.page.next_try', { time: formatWait(left) }) : t('dash.page.trying_now')}
    </p>
  )
}

function OverviewLink({ children, className = 'lx-btn lx-btn--secondary ed-btn' }: { children: React.ReactNode; className?: string }) {
  return (
    <a
      className={className}
      href={OVERVIEW}
      onClick={(event) => {
        if (!isPlainClick(event)) return
        event.preventDefault()
        navigateSearch(OVERVIEW)
      }}
    >
      {children}
    </a>
  )
}

function ViewTabs({ views, current, onPick }: { views: { id: string; title: string }[]; current: string; onPick: (id: string) => void }) {
  const { t } = useTranslation('extended_dashboards')
  const refs = React.useRef<Record<string, HTMLButtonElement | null>>({})
  const move = (event: React.KeyboardEvent, index: number) => {
    const last = views.length - 1
    const next = event.key === 'ArrowRight' ? (index + 1) % views.length : event.key === 'ArrowLeft' ? (index + last) % views.length : event.key === 'Home' ? 0 : event.key === 'End' ? last : -1
    if (next < 0) return
    event.preventDefault()
    onPick(views[next].id)
    refs.current[views[next].id]?.focus()
  }
  return (
    <div className="lx-tabs ed-tabs" role="tablist" aria-label={t('dash.page.views')}>
      {views.map((view, i) => (
        <button
          key={view.id}
          ref={(el) => { refs.current[view.id] = el }}
          type="button"
          role="tab"
          id={`ed-tab-${view.id}`}
          aria-selected={view.id === current}
          aria-controls="ed-panel"
          tabIndex={view.id === current ? 0 : -1}
          className={`lx-tab${view.id === current ? ' lx-tab--active' : ''}`}
          onClick={() => onPick(view.id)}
          onKeyDown={(event) => move(event, i)}
        >
          {view.title}
        </button>
      ))}
    </div>
  )
}

export function DashboardPage({ id, viewParam, kiosk }: { id: string; viewParam: string | null; kiosk: boolean }) {
  useStyle()
  const { t } = useTranslation('extended_dashboards')
  const doc = useDashboardDoc(id, { kiosk })
  const catalog = useCatalog({ kiosk })
  // No card renders before the card catalog (the schemas) is there.
  const state = gateOnCatalog(doc.state, catalog.state)
  const { refresh } = doc
  const retry = () => {
    doc.retry()
    catalog.retry()
  }
  const [full, setFull] = React.useState(kiosk)
  const link = useLink()

  const data = state.phase === 'ready' ? state.data : null
  const view = data ? pickView(data, viewParam) : null
  const viewId = view?.id ?? null
  const canControl = data && viewId ? data.can_control[viewId] === true : false

  // One stream per shown view; switching closes the old one first.
  const refreshRef = React.useRef(refresh)
  refreshRef.current = refresh
  // A reload event (also: the stream came back) may mean card packages came or went: ask again.
  const [reloads, setReloads] = React.useState(0)
  const refreshAndNote = React.useCallback(async () => {
    await refreshRef.current()
    setReloads((n) => n + 1)
  }, [])
  const streaming = data !== null && viewId !== null
  React.useEffect(() => {
    if (!streaming || !viewId) return
    const stream = new ViewStream({ dashboardId: id, view: viewId, refreshDocument: refreshAndNote })
    stream.start()
    return () => stream.stop()
  }, [id, viewId, streaming, refreshAndNote])

  // Popups belong to the view they were opened in.
  React.useEffect(() => resetOverlays, [viewId])
  React.useEffect(() => () => setSession(null), [])

  // The bundles of the card packages this dashboard uses; its cards show a placeholder until theirs is in.
  useCardPacks(id, data ? data.card_types : null, reloads)
  const packs = usePacksRevision()
  const rules = React.useMemo(() => (view ? buildRules([...view.header, ...view.cards, ...view.side], schemaOf, canControl) : null), [view, canControl, packs])
  // A layout effect: the cards' own effects (their first query, `useCardData`) run after every
  // layout effect, so the session is there when they ask. A passive effect here ran after theirs.
  React.useLayoutEffect(() => {
    if (viewId && rules) setSession({ dashboardId: id, view: viewId, rules })
  }, [id, viewId, rules])

  const setView = React.useCallback((next: string) => navigateSearch(patchSearch(window.location.search, { view: next })), [])
  const api = React.useMemo<DashboardApi | null>(() => {
    if (!data || !view) return null
    const all: CardConfig[] = [...view.header, ...view.cards, ...view.side]
    return {
      id: data.dashboard.id,
      title: data.dashboard.title,
      view: { id: view.id, title: view.title },
      views: data.dashboard.views.map((v) => ({ id: v.id, title: v.title })),
      setView,
      layout: data.dashboard.layout,
      canControl,
      featureControl: data.feature_control,
      features: data.dashboard.features,
      cards: (type) => (type ? all.filter((c) => c.type === type) : all),
    }
  }, [data, view, canControl, setView])

  // Escape leaves fullscreen (a kiosk has no way out on purpose). A dialog that
  // handled the key has called preventDefault.
  React.useEffect(() => {
    if (!full || kiosk) return
    const onKey = (event: KeyboardEvent) => event.key === 'Escape' && !event.defaultPrevented && setFull(false)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [full, kiosk])

  const skin: Skin = data?.dashboard.layout.type === 'stage' ? 'stage' : 'grid'
  // `unavailable` (a stream limit) keeps the last values too, see stream.ts `STALE_LIMIT_MS`.
  const stale = link.phase === 'retrying' || link.phase === 'unavailable' || (state.phase === 'ready' && state.offline)
  const shownCards = view ? arrange(view.header).length + arrange(view.cards).length + arrange(view.side).length : 0
  const views = data?.dashboard.views ?? []

  // In fullscreen the stage carries its tools in its own header strip; the dock is for the other cases.
  const stageShown = Boolean(data && view && shownCards > 0 && skin === 'stage')
  const stageTools = full && view ? <FullTools views={views} current={view.id} onPick={setView} kiosk={kiosk} onLeave={() => setFull(false)} /> : undefined

  let content: React.ReactNode
  if (state.phase === 'loading') {
    content = <Skeleton />
  } else if (state.phase === 'offline') {
    content = (
      <StateBlock icon="wifi_off" title={t('dash.page.offline_title')} body={t('dash.page.offline_body')}>
        <RetryNote nextAt={state.nextAt} />
        <button type="button" className="lx-btn lx-btn--primary ed-btn" onClick={retry}>{t('dash.common.retry')}</button>
      </StateBlock>
    )
  } else if (state.phase === 'error') {
    const missing = state.status === 404
    const forbidden = state.status === 403
    content = (
      <StateBlock
        icon={forbidden ? 'lock' : 'help'}
        title={missing ? t('dash.page.not_found_title') : forbidden ? t('dash.page.forbidden_title') : t('dash.page.error_title')}
        body={missing ? t('dash.page.not_found_body') : forbidden ? t('dash.page.forbidden_body') : t(errorTextKey(state.code, state.status))}
      >
        <RetryNote nextAt={state.nextAt} />
        <button type="button" className="lx-btn lx-btn--primary ed-btn" onClick={retry}>{t('dash.common.retry')}</button>
        <OverviewLink>{t('dash.page.to_overview')}</OverviewLink>
      </StateBlock>
    )
  } else if (api && view && data) {
    const ctx = { api, canControl, skin, connectors: data.connectors }
    content = (
      <DashboardContext.Provider value={ctx}>
        {shownCards === 0 ? (
          <StateBlock icon="dashboard" title={t('dash.page.empty_title')} body={t('dash.page.empty_body')} />
        ) : data.dashboard.layout.type === 'stage' ? (
          <StageLayout key={view.id} view={view} layout={data.dashboard.layout} full={full} tools={stageTools} />
        ) : (
          <GridLayout key={view.id} view={view} />
        )}
      </DashboardContext.Provider>
    )
  } else {
    content = <StateBlock icon="dashboard" title={t('dash.page.empty_title')} body={t('dash.page.empty_body')} />
  }

  const note =
    link.phase === 'unavailable' ? (
      <p className="ed-note" role="status">
        <Icon name="cloud_off" size={16} />
        <span>{t('dash.stream.lead')} {t(streamNoteKey(link.code))}</span>
      </p>
    ) : state.phase === 'ready' && state.offline ? (
      <p className="ed-note" role="status">
        <Icon name="wifi_off" size={16} />
        <span>{t('dash.page.stale_note')}</span>
        <button type="button" className="lx-btn lx-btn--ghost lx-btn--sm ed-btn" onClick={retry}>{t('dash.common.retry')}</button>
      </p>
    ) : null

  const title = data?.dashboard.title ?? ''
  return (
    <div className={`ed-root ed-root--${skin}${full ? ' ed-root--full' : ''}${kiosk ? ' ed-root--kiosk' : ''}${stale ? ' ed-stale' : ''}`}>
      {!full && (
        <header className="ed-chrome ed-chrome--page" data-ed-page>
          <OverviewLink className="ed-back">
            <Icon name="arrow_back" size={18} />
            <span className="ed-chrome__label">{t('dash.page.back')}</span>
          </OverviewLink>
          <h1 className="ed-chrome__title ed-clip">{title}</h1>
          {views.length > 1 && view && <ViewTabs views={views} current={view.id} onPick={setView} />}
          <span className="ed-chrome__grow" />
          <LinkBadge />
          {data?.manage === true && <EditButton dashboardId={id} />}
          {state.phase === 'ready' && (
            <button type="button" className="ed-iconbtn" onClick={() => setFull(true)} aria-label={t('dash.page.enter_full')} title={t('dash.page.enter_full')}>
              <Icon name="fullscreen" size={20} />
            </button>
          )}
        </header>
      )}
      {!full && note}
      {!full && data?.manage === true && <AccountsHint connectors={data.connectors} />}
      <div className="ed-panel" id="ed-panel" role={views.length > 1 ? 'tabpanel' : undefined} aria-labelledby={views.length > 1 && view ? `ed-tab-${view.id}` : undefined}>
        {content}
      </div>
      {full && !stageShown && (
        <div className="ed-dock" data-ed-page>
          <LinkBadge />
          {link.phase === 'unavailable' && <span className="ed-badge"><Icon name="cloud_off" size={14} />{t('dash.link.static')}</span>}
          {views.length > 1 && view && (
            <div className="ed-dock__views" role="group" aria-label={t('dash.page.views')}>
              {views.map((v) => (
                <button key={v.id} type="button" className="ed-dock__btn" aria-pressed={v.id === view.id} onClick={() => setView(v.id)}>{v.title}</button>
              ))}
            </div>
          )}
          {!kiosk && (
            <button type="button" className="ed-iconbtn ed-dock__exit" onClick={() => setFull(false)} aria-label={t('dash.page.leave_full')} title={t('dash.page.leave_full')}>
              <Icon name="fullscreen_exit" size={20} />
            </button>
          )}
        </div>
      )}
      {/* The skeleton, states and dialogs of the non-layout cases share one overlay layer. */}
      {!(data && view && shownCards > 0) && <Overlays />}
    </div>
  )
}
