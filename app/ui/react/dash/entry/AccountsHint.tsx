// On a dashboard whose data source has no account yet: the way to the accounts
// tab, for users who may manage. Everybody else only sees the notice on the cards.
import React from 'react'
import { useTranslation } from 'react-i18next'
import { Icon } from '../icons'
import { isPlainClick, manageSearch, navigateSearch } from '../location'
import { useConnectors } from '../store'
import type { ConnectorAccess } from '../types'
import { preloadManage } from './loader'

/** Names of the connectors without an account for the caller; the stream's list wins over the document's. */
export function connectorsWithoutAccount(live: readonly ConnectorAccess[], fromDocument: readonly ConnectorAccess[]): string[] {
  const seen = new Set(live.map((c) => c.connector))
  return [...live, ...fromDocument.filter((c) => !seen.has(c.connector))].filter((c) => c.access === 'missing').map((c) => c.connector)
}

export function AccountsHint({ connectors }: { connectors: readonly ConnectorAccess[] }) {
  const { t } = useTranslation('extended_dashboards')
  const missing = connectorsWithoutAccount(useConnectors(), connectors)
  if (missing.length === 0) return null
  const href = manageSearch({ page: 'tab', tab: 'accounts' }, window.location.search)
  return (
    <p className="ed-note" role="status">
      <Icon name="key" size={16} />
      <span>{t('dash.access.missing_manage', { connector: missing.join(', ') })}</span>
      <a
        className="lx-btn lx-btn--secondary lx-btn--sm ed-btn"
        href={href}
        onPointerEnter={preloadManage}
        onFocus={preloadManage}
        onClick={(event) => {
          if (!isPlainClick(event)) return
          event.preventDefault()
          navigateSearch(href)
        }}
      >
        {t('dash.access.set_up')}
      </a>
    </p>
  )
}
