// The access tab ("Rechte"): the access.yaml of the source `local` in the same
// editor, and next to it what the host has registered at the core.
import React from 'react'
import { useTranslation } from 'react-i18next'
import { dashApi } from '../api'
import { isPlainClick, manageSearch, navigatePath, navigateSearch } from '../location'
import type { AccessBody, DocBody, Registration, RegistrationProblem } from '../types'
import { DocumentEditor } from './DocumentEditor'
import { useRemote } from './hooks'
import { MIcon } from './icons'
import { ACCESS_FILE } from './names'
import { buildTemplate } from './templates'
import { LoadError, ViewLink, useNumber, Skeleton } from './ui'

const KNOWN_PROBLEMS = new Set([
  'source_without_model', 'invalid_id', 'reserved_permission', 'permission_conflict', 'invalid_label', 'invalid_description',
  'permission_auto_declared', 'reserved_role', 'role_conflict', 'role_id_too_long', 'role_too_many_permissions',
  'role_permission_dropped', 'group_mapping_not_allowed', 'invalid_group', 'too_many_groups', 'too_many_permissions', 'too_many_roles',
])

const toDoc = (a: AccessBody): DocBody => ({
  source: a.source,
  path: a.path,
  kind: 'access',
  dashboard_id: null,
  content: a.content,
  revision: a.revision,
  content_hash: a.content_hash,
  error: a.error,
  error_at: null,
  updated_at: null,
  updated_by: '',
  writable: true,
  editable: true,
  has_history: true,
})

function Problem({ problem }: { problem: RegistrationProblem }) {
  const { t } = useTranslation('extended_dashboards')
  const known = KNOWN_PROBLEMS.has(problem.code)
  const info = problem.level === 'info'
  return (
    <li className="ed-mg-issue ed-mg-issue--plain">
      <span className={`ed-mg-issue__ic ed-mg-issue__ic--${info ? 'info' : 'warning'}`}><MIcon name={info ? 'info' : 'warning_shape'} size={16} /></span>
      <span className="ed-mg-issue__text">
        <span className="ed-mg-issue__msg">
          <span className="ed-mg-sr">{t(info ? 'dash.manage.access.level_info' : 'dash.manage.access.level_warning')}: </span>
          {known ? t(`dash.manage.access.problem.${problem.code}`, { id: problem.id ?? '', source: problem.source ?? '' }) : problem.message}
        </span>
        <span className="ed-mg-issue__meta">
          {problem.id && <code>{problem.id}</code>}
          {problem.source && <span className="ed-mg-badge ed-mg-badge--source">{problem.source}</span>}
          {known && problem.message && <span className="ed-mg-quiet ed-clip" title={problem.message}>{problem.message}</span>}
        </span>
      </span>
    </li>
  )
}

function RegistrationPanel({ registration, loading, onRetry, failed }: { registration: Registration | null; loading: boolean; onRetry: () => void; failed: boolean }) {
  const { t } = useTranslation('extended_dashboards')
  const number = useNumber()
  let head: React.ReactNode
  if (!registration) {
    head = failed ? (
      <p className="ed-mg-quiet">{t('dash.manage.access.reg_failed_load')} <button type="button" className="ed-mg-linkbtn" onClick={onRetry}>{t('dash.common.retry')}</button></p>
    ) : (
      <div className="ed-mg-skel-lines" aria-hidden="true">{[0, 1, 2].map((i) => <div key={i} className="ed-skel__bar" />)}</div>
    )
  } else if (!registration.supported || registration.status === 'unsupported') {
    head = (
      <>
        <p className="ed-mg-status ed-mg-status--warn"><MIcon name="warning_shape" size={16} /><span>{t('dash.manage.access.unsupported')}</span></p>
        <p>{t('dash.manage.access.unsupported_effect')}</p>
        <p className="ed-mg-quiet">{t('dash.manage.access.unsupported_next')}</p>
      </>
    )
  } else if (registration.status === 'failed') {
    head = (
      <>
        <p className="ed-mg-status ed-mg-status--bad"><MIcon name="error_shape" size={16} /><span>{t('dash.manage.access.failed')}</span></p>
        <p>{t('dash.manage.access.failed_next')}</p>
        {registration.error && <p className="ed-mg-quiet ed-mg-reason">{registration.error}</p>}
      </>
    )
  } else {
    head = (
      <>
        <p className="ed-mg-status ed-mg-status--ok"><MIcon name="check_circle" size={16} /><span>{t('dash.manage.access.registered')}</span></p>
        <dl className="ed-mg-facts ed-mg-facts--tight">
          <dt>{t('dash.manage.access.permissions')}</dt><dd className="ed-num">{number.format(registration.permissions)}</dd>
          <dt>{t('dash.manage.access.roles')}</dt><dd className="ed-num">{number.format(registration.roles)}</dd>
        </dl>
      </>
    )
  }
  const list = registration?.problem_list ?? []
  return (
    <section className={`lx-card ed-mg-panel${loading ? ' ed-busy' : ''}`} aria-labelledby="ed-mg-reg-h">
      <h2 className="ed-mg-panel__h" id="ed-mg-reg-h">{t('dash.manage.access.reg_title')}</h2>
      {head}
      {registration && registration.supported && (
        list.length > 0 ? (
          <>
            <h3 className="ed-mg-panel__sub">{t('dash.manage.access.problems', { count: list.length })}</h3>
            <ul className="ed-mg-issues">{list.map((p, i) => <Problem key={`${p.code}${p.id ?? ''}${i}`} problem={p} />)}</ul>
          </>
        ) : registration.status !== 'failed' ? <p className="ed-mg-quiet">{t('dash.manage.access.no_problems')}</p> : null
      )}
    </section>
  )
}

function AssignPanel() {
  const { t } = useTranslation('extended_dashboards')
  return (
    <section className="lx-card ed-mg-panel" aria-labelledby="ed-mg-assign-h">
      <h2 className="ed-mg-panel__h" id="ed-mg-assign-h">{t('dash.manage.access.assign_title')}</h2>
      <p>{t('dash.manage.access.assign_body')}</p>
      <p>
        <a
          className="lx-btn lx-btn--secondary ed-btn"
          href="/users"
          onClick={(event) => {
            if (!isPlainClick(event)) return
            event.preventDefault()
            navigatePath('/users')
          }}
        >
          <MIcon name="users" size={16} />{t('dash.manage.access.assign_link')}
        </a>
      </p>
      <p className="ed-mg-quiet">
        {t('dash.manage.access.others')} <ViewLink view={{ page: 'tab', tab: 'documents' }} className="ed-mg-link">{t('dash.manage.access.others_link')}</ViewLink>
      </p>
    </section>
  )
}

export function AccessTab() {
  const { t } = useTranslation('extended_dashboards')
  const remote = useRemote((signal) => dashApi.access(signal), 'access')
  const [registration, setRegistration] = React.useState<Registration | null>(null)
  const [regLoading, setRegLoading] = React.useState(false)
  const [regFailed, setRegFailed] = React.useState(false)

  const refreshRegistration = React.useCallback(async () => {
    setRegLoading(true)
    try {
      setRegistration((await dashApi.access()).registration)
      setRegFailed(false)
    } catch {
      setRegFailed(true)
    } finally {
      setRegLoading(false)
    }
  }, [])
  React.useEffect(() => {
    if (remote.data) setRegistration(remote.data.registration)
  }, [remote.data])

  const load = React.useCallback(async (signal?: AbortSignal): Promise<DocBody> => {
    const body = await dashApi.access(signal)
    setRegistration(body.registration)
    return toDoc(body)
  }, [])
  const save = React.useCallback((text: string, rev: number) => dashApi.saveAccess(text, rev), [])
  // The host registers after it has re-read the catalog; look again a moment after a save.
  const afterSave = React.useCallback(() => {
    void refreshRegistration()
    window.setTimeout(() => void refreshRegistration(), 2500)
  }, [refreshRegistration])

  const stored = remote.data
  if (!stored) {
    if (remote.error) return <LoadError error={remote.error} starting={remote.starting} onRetry={remote.reload} />
    return (
      <Skeleton starting={remote.starting}>
        <div className="ed-mg-edgrid">
          <div className="ed-skel__card ed-mg-skel__editor" />
          <div className="ed-skel__card ed-mg-skel__side" />
        </div>
      </Skeleton>
    )
  }
  const empty = stored.revision === 0 && !stored.content

  return (
    <div className="ed-mg-accesstab">
      <p className="ed-mg-lead">{t('dash.manage.access.lead')}</p>
      {empty && <p className="ed-mg-quiet">{t('dash.manage.access.empty')}</p>}
      <DocumentEditor
        key={empty ? 'draft' : 'stored'}
        source="local"
        path={ACCESS_FILE}
        kind="access"
        compactTitle
        load={empty ? undefined : load}
        draft={empty ? buildTemplate('access', { id: '', title: '', comment: '' }) : undefined}
        save={save}
        onSaved={afterSave}
        onCreated={() => {
          remote.reload()
          navigateSearch(manageSearch({ page: 'tab', tab: 'access' }, window.location.search), 'replace', true)
        }}
        aside={
          <>
            <RegistrationPanel registration={registration} loading={regLoading} onRetry={() => void refreshRegistration()} failed={regFailed} />
            <AssignPanel />
          </>
        }
      />
    </div>
  )
}
