// The management page of the dashboard runtime: documents, sources and access
// in three tabs, the editor of one document, and the new-document flow.
import React from 'react'
import { useTranslation } from 'react-i18next'
import { isPlainClick, manageSearch, navigateSearch } from '../location'
import type { ManageTab, ManageView } from '../location'
import { Icon } from '../icons'
import { Overlays } from '../ui/Overlays'
import { resetOverlays } from '../uiState'
import { useStyle } from '../pages/useStyle'
import { AccessTab } from './AccessTab'
import { AccountsTab } from './AccountsTab'
import { DocumentsTab } from './DocumentsTab'
import { EditorPage } from './EditorPage'
import { useManageStyle } from './manageStyle'
import { NewDocument } from './NewDocument'
import { SourcesTab } from './SourcesTab'
import { ConfirmHost, Forbidden, SearchLink, ViewLink, cancelConfirm, Skeleton } from './ui'
import { MIcon } from './icons'

const TABS: { id: ManageTab; key: string }[] = [
  { id: 'documents', key: 'dash.manage.tabs.documents' },
  { id: 'sources', key: 'dash.manage.tabs.sources' },
  { id: 'access', key: 'dash.manage.tabs.access' },
  { id: 'accounts', key: 'dash.manage.tabs.accounts' },
]

function Tabs({ current }: { current: ManageTab }) {
  const { t } = useTranslation('extended_dashboards')
  return (
    <nav className="lx-tabs ed-tabs ed-mg-tabs" aria-label={t('dash.manage.tabs.label')}>
      {TABS.map((tab) => {
        const href = manageSearch({ page: 'tab', tab: tab.id }, window.location.search)
        return (
          <a
            key={tab.id}
            href={href}
            className={`lx-tab${tab.id === current ? ' lx-tab--active' : ''}`}
            aria-current={tab.id === current ? 'page' : undefined}
            onClick={(event) => {
              if (!isPlainClick(event)) return
              event.preventDefault()
              if (tab.id !== current) navigateSearch(href)
            }}
          >
            {t(tab.key)}
          </a>
        )
      })}
    </nav>
  )
}

function TabsPage({ tab }: { tab: ManageTab }) {
  const { t } = useTranslation('extended_dashboards')
  return (
    <>
      <header className="ed-chrome ed-mg-chrome">
        <SearchLink search="?overview=1" className="ed-back">
          <Icon name="arrow_back" size={18} />
          <span>{t('dash.page.back')}</span>
        </SearchLink>
        <h1 className="ed-chrome__title ed-clip">{t('dash.manage.title')}</h1>
        <span className="ed-chrome__grow" />
        {tab === 'documents' && (
          <ViewLink view={{ page: 'new' }} className="lx-btn lx-btn--primary ed-btn">
            <MIcon name="plus" size={16} />
            {t('dash.manage.docs.new')}
          </ViewLink>
        )}
      </header>
      <Tabs current={tab} />
      <div className="ed-mg-tabpanel" key={tab}>
        {tab === 'documents' && <DocumentsTab />}
        {tab === 'sources' && <SourcesTab />}
        {tab === 'access' && <AccessTab />}
        {tab === 'accounts' && <AccountsTab />}
      </div>
    </>
  )
}

/** `access` is the loader's answer to "may this user manage?" (null while it is asked). */
export function ManagePage({ view, access }: { view: ManageView; access: 'yes' | 'no' | 'unknown' | null }) {
  useStyle()
  useManageStyle()
  React.useEffect(() => () => {
    cancelConfirm()
    resetOverlays()
  }, [])

  let content: React.ReactNode
  if (access === null) {
    content = (
      <Skeleton starting={false}>
        <div className="ed-skel__bar" />
        {[0, 1, 2].map((i) => <div key={i} className="ed-skel__card ed-mg-skel__row" />)}
      </Skeleton>
    )
  } else if (access === 'no') {
    content = <Forbidden />
  } else if (view.page === 'editor') {
    content = <EditorPage key={`${view.source}/${view.path}`} source={view.source} path={view.path} />
  } else if (view.page === 'new') {
    content = <NewDocument />
  } else {
    content = <TabsPage tab={view.tab} />
  }

  return (
    <div className="ed-root ed-root--grid ed-mg">
      <div className="ed-mg-page" data-ed-page>{content}</div>
      <Overlays />
      <ConfirmHost />
    </div>
  )
}
