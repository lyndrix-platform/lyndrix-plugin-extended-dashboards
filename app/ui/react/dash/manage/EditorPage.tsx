// The editor of one stored document (`?manage=1&doc=<source>/<path>`).
import React from 'react'
import { useTranslation } from 'react-i18next'
import { dashApi } from '../api'
import { manageSearch, navigateSearch } from '../location'
import type { DocBody } from '../types'
import { DocumentEditor } from './DocumentEditor'
import { MIcon } from './icons'
import { ViewLink } from './ui'

export function EditorPage({ source, path }: { source: string; path: string }) {
  const { t } = useTranslation('extended_dashboards')
  const back = (
    <ViewLink view={{ page: 'tab', tab: 'documents' }} className="ed-back">
      <MIcon name="arrow_back" size={18} />
      <span>{t('dash.manage.editor.back')}</span>
    </ViewLink>
  )
  const load = React.useCallback((signal?: AbortSignal): Promise<DocBody> => dashApi.document(source, path, signal), [source, path])
  const save = React.useCallback((text: string, rev: number) => dashApi.saveDocument(source, path, text, rev), [source, path])
  return (
    <DocumentEditor
      source={source}
      path={path}
      kind={path === 'access.yaml' ? 'access' : 'dashboard'}
      load={load}
      save={save}
      back={back}
      onDeleted={() => navigateSearch(manageSearch({ page: 'tab', tab: 'documents' }), 'replace', true)}
    />
  )
}
