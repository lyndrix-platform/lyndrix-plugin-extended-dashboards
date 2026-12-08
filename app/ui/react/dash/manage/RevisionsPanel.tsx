// Revisions of a document in a `db` source: the list, a read-only look at an
// older one, and "restore" (which becomes a new revision). Other source types
// say where the history lives instead.
import React from 'react'
import { useTranslation } from 'react-i18next'
import type { RevisionItem, SourceType } from '../types'
import { MIcon } from './icons'
import { BusyButton, Time } from './ui'

export interface RevisionsPanelProps {
  hasHistory: boolean
  sourceType: SourceType | null
  items: RevisionItem[] | null
  loading: boolean
  failed: boolean
  currentRevision: number
  viewing: number | null
  loadingView: number | null
  restoring: boolean
  canRestore: boolean
  onView: (revision: number) => void
  onRestore: (revision: number) => void
  onRetry: () => void
}

export function RevisionsPanel(props: RevisionsPanelProps) {
  const { t } = useTranslation('extended_dashboards')
  const { hasHistory, sourceType, items, loading, failed, currentRevision, viewing, loadingView, restoring, canRestore, onView, onRestore, onRetry } = props
  if (!hasHistory) {
    return (
      <section className="lx-card ed-mg-panel" aria-labelledby="ed-mg-rev-h">
        <h2 className="ed-mg-panel__h" id="ed-mg-rev-h">{t('dash.manage.revisions.title')}</h2>
        <p className="ed-mg-quiet">{t(sourceType === 'git' ? 'dash.manage.revisions.git' : sourceType === 'path' ? 'dash.manage.revisions.path' : 'dash.manage.revisions.none')}</p>
      </section>
    )
  }
  return (
    <section className="lx-card ed-mg-panel" aria-labelledby="ed-mg-rev-h">
      <h2 className="ed-mg-panel__h" id="ed-mg-rev-h">{t('dash.manage.revisions.title')}</h2>
      {failed && !items ? (
        <p className="ed-mg-quiet">
          {t('dash.manage.revisions.failed')} <button type="button" className="ed-mg-linkbtn" onClick={onRetry}>{t('dash.common.retry')}</button>
        </p>
      ) : !items ? (
        <div className="ed-mg-skel-lines" aria-hidden="true">{[0, 1, 2].map((i) => <div key={i} className="ed-skel__bar" />)}</div>
      ) : items.length === 0 ? (
        <p className="ed-mg-quiet">{t('dash.manage.revisions.empty')}</p>
      ) : (
        <>
          <p className="ed-mg-quiet">{t('dash.manage.revisions.intro', { count: items.length })}</p>
          <ul className={`ed-mg-revs${loading ? ' ed-busy' : ''}`}>
            {items.map((rev) => {
              const isCurrent = rev.revision === currentRevision
              const isViewing = viewing === rev.revision
              return (
                <li key={rev.revision} className={`ed-mg-rev${isViewing ? ' ed-mg-rev--on' : ''}`}>
                  <div className="ed-mg-rev__text">
                    <span className="ed-mg-rev__no ed-num">{t('dash.manage.revisions.number', { n: rev.revision })}</span>
                    {isCurrent && <span className="ed-mg-chip">{t('dash.manage.revisions.current')}</span>}
                    <span className="ed-mg-quiet"><Time at={rev.updated_at} />{rev.updated_by ? ` · ${rev.updated_by}` : ''}</span>
                  </div>
                  <div className="ed-mg-rev__actions">
                    <BusyButton
                      className="lx-btn lx-btn--ghost lx-btn--sm ed-btn"
                      icon="preview"
                      busy={loadingView === rev.revision}
                      aria-pressed={isViewing}
                      onClick={() => onView(rev.revision)}
                      aria-label={t('dash.manage.revisions.view_n', { n: rev.revision })}
                    >
                      {t('dash.manage.revisions.view')}
                    </BusyButton>
                    {!isCurrent && canRestore && (
                      <BusyButton
                        className="lx-btn lx-btn--ghost lx-btn--sm ed-btn"
                        icon="restore"
                        busy={restoring && isViewing}
                        disabled={restoring}
                        onClick={() => onRestore(rev.revision)}
                        aria-label={t('dash.manage.revisions.restore_n', { n: rev.revision })}
                      >
                        {t('dash.manage.revisions.restore')}
                      </BusyButton>
                    )}
                  </div>
                </li>
              )
            })}
          </ul>
        </>
      )}
      <p className="ed-mg-quiet"><MIcon name="info" size={13} /> {t('dash.manage.revisions.note')}</p>
    </section>
  )
}
