// "Bearbeiten" in the chrome of a dashboard: opens the editor of the document
// that defines it. The document is found by dashboard id in GET /documents.
import React from 'react'
import { useTranslation } from 'react-i18next'
import { Pencil } from 'lucide-react'
import { DashApiError, dashApi } from '../api'
import { errorKey } from '../errors'
import { Icon } from '../icons'
import { manageSearch, navigateSearch } from '../location'
import { showToast } from '../uiState'
import { preloadManage } from './loader'

export function EditButton({ dashboardId }: { dashboardId: string }) {
  const { t } = useTranslation('extended_dashboards')
  const [busy, setBusy] = React.useState(false)
  const open = async () => {
    setBusy(true)
    preloadManage()
    try {
      const { documents } = await dashApi.documents({ kind: 'dashboard' })
      const doc = documents.find((d) => d.dashboard_id === dashboardId)
      if (!doc) {
        showToast({ tone: 'error', key: 'dash.manage.edit_missing' })
        return
      }
      navigateSearch(manageSearch({ page: 'editor', source: doc.source, path: doc.path }, window.location.search))
    } catch (err) {
      showToast({ tone: 'error', key: errorKey(err instanceof DashApiError ? err : { code: 'network', status: 0 }) })
    } finally {
      setBusy(false)
    }
  }
  return (
    <button type="button" className="lx-btn lx-btn--secondary ed-btn" disabled={busy} aria-busy={busy || undefined} onClick={() => void open()} onPointerEnter={preloadManage} onFocus={preloadManage}>
      {busy ? <Icon name="progress" size={16} className="ed-spin" /> : <Pencil size={16} aria-hidden="true" focusable="false" />}
      <span className="ed-chrome__label">{t('dash.manage.edit')}</span>
    </button>
  )
}
