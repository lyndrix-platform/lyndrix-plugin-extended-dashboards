// "Bearbeiten" in the chrome of a dashboard: opens the editor of the document
// that defines it. The document is found by dashboard id in GET /documents.
import React from 'react'
import { useTranslation } from 'react-i18next'
import { dashApi } from '../api'
import { manageSearch, navigateSearch } from '../location'
import { showToast } from '../uiState'
import { toApiError } from './hooks'
import { BusyButton, errorKey } from './ui'

export function EditButton({ dashboardId }: { dashboardId: string }) {
  const { t } = useTranslation('extended_dashboards')
  const [busy, setBusy] = React.useState(false)
  const open = async () => {
    setBusy(true)
    try {
      const { documents } = await dashApi.documents({ kind: 'dashboard' })
      const doc = documents.find((d) => d.dashboard_id === dashboardId)
      if (!doc) {
        showToast({ tone: 'error', key: 'dash.manage.edit_missing' })
        return
      }
      navigateSearch(manageSearch({ page: 'editor', source: doc.source, path: doc.path }, window.location.search))
    } catch (err) {
      showToast({ tone: 'error', key: errorKey(toApiError(err)) })
    } finally {
      setBusy(false)
    }
  }
  return (
    <BusyButton className="lx-btn lx-btn--secondary ed-btn" icon="edit" busy={busy} onClick={() => void open()}>
      {t('dash.manage.edit')}
    </BusyButton>
  )
}
