// The sources tab: where documents come from, how each was last read, whether
// Lyndrix can write to it, and the actions on it.
import React from 'react'
import { useTranslation } from 'react-i18next'
import { dashApi } from '../api'
import type { CheckWriteBody, SourceItem, SyncReport } from '../types'
import { openSheet, showToast } from '../uiState'
import { toApiError, useRemote } from './hooks'
import { IssueText } from './IssueText'
import { MIcon } from './icons'
import { PacksSection } from './PacksSection'
import { countErrors, severityOf } from './issues'
import { SourceSheet } from './SourceSheet'
import { BusyButton, LoadError, Time, ViewLink, confirmAction, errorKey, useNumber, Skeleton } from './ui'

const RESTRICTED = 'the remote reported an error (details are shown to administrators)'

type Result =
  | { kind: 'sync'; report: SyncReport; at: number }
  | { kind: 'sync_error'; code: string; message: string; at: number }
  | { kind: 'check'; body: CheckWriteBody; at: number }
  | { kind: 'check_error'; code: string; message: string; at: number }

type Busy = 'sync' | 'check' | 'delete'

function typeIcon(type: string): string {
  return type === 'git' ? 'git' : type === 'path' ? 'folder' : 'database'
}

/** The text of a server error that is for operators (English, may name hosts); shown quietly, never as the headline. */
function ServerText({ text }: { text: string }) {
  const { t } = useTranslation('extended_dashboards')
  if (!text) return null
  if (text === RESTRICTED) return <p className="ed-mg-quiet">{t('dash.manage.source.restricted')}</p>
  return <p className="ed-mg-quiet ed-mg-reason"><span className="ed-mg-sr">{t('dash.manage.source.server_says')} </span>{text}</p>
}

function ResultPanel({ source, result, onClose, onRetry }: { source: SourceItem; result: Result; onClose: () => void; onRetry: () => void }) {
  const { t } = useTranslation('extended_dashboards')
  let body: React.ReactNode
  let tone: 'ok' | 'bad' | 'info' = 'info'
  if (result.kind === 'sync') {
    const r = result.report
    const rejected = Object.entries(r.rejected)
    tone = rejected.length ? 'bad' : 'ok'
    body = (
      <>
        <strong>{t('dash.manage.source.sync_done')}</strong>
        <p className="ed-mg-counts">
          <span><b className="ed-num">{r.created.length}</b> {t('dash.manage.source.count_created')}</span>
          <span><b className="ed-num">{r.updated.length}</b> {t('dash.manage.source.count_updated')}</span>
          <span><b className="ed-num">{r.unchanged}</b> {t('dash.manage.source.count_unchanged')}</span>
          <span><b className="ed-num">{r.removed.length}</b> {t('dash.manage.source.count_removed')}</span>
          <span><b className="ed-num">{rejected.length}</b> {t('dash.manage.source.count_rejected')}</span>
        </p>
        {!r.changed && rejected.length === 0 && <p className="ed-mg-quiet">{t('dash.manage.source.sync_nothing')}</p>}
        {r.created.length > 0 && <p className="ed-mg-quiet">{t('dash.manage.source.list_created')} <code>{r.created.join(', ')}</code></p>}
        {r.updated.length > 0 && <p className="ed-mg-quiet">{t('dash.manage.source.list_updated')} <code>{r.updated.join(', ')}</code></p>}
        {r.removed.length > 0 && <p className="ed-mg-quiet">{t('dash.manage.source.list_removed')} <code>{r.removed.join(', ')}</code></p>}
        {rejected.length > 0 && (
          <>
            <p>{t('dash.manage.source.rejected_lead')}</p>
            <ul className="ed-mg-plain">
              {rejected.map(([path, issues]) => (
                <li key={path}>
                  <ViewLink view={{ page: 'editor', source: source.name, path }} className="ed-mg-link"><code>{path}</code></ViewLink>
                  {' '}
                  <span className="ed-mg-quiet">{t('dash.manage.source.rejected_issues', { count: countErrors(issues) || issues.length })}</span>
                  {(() => {
                    const first = issues.find((i) => severityOf(i) === 'error') ?? issues[0]
                    return first ? <span className="ed-mg-quiet">: <IssueText issue={first} className="ed-mg-issue__headline" /></span> : null
                  })()}
                </li>
              ))}
            </ul>
          </>
        )}
        {r.notes.map((note) => <p key={note} className="ed-mg-quiet">{t('dash.manage.source.note')} {note.startsWith('the source is empty') ? t('dash.manage.source.note_empty') : note}</p>)}
      </>
    )
  } else if (result.kind === 'sync_error') {
    tone = 'bad'
    body = (
      <>
        <strong>{t('dash.manage.source.sync_failed')}</strong>
        <p>{t(errorKey({ code: result.code, status: 502 }))}</p>
        <ServerText text={result.message} />
        {result.code === 'source_busy' ? (
          <p><button type="button" className="lx-btn lx-btn--secondary lx-btn--sm ed-btn" onClick={onRetry}>{t('dash.common.retry')}</button></p>
        ) : <p className="ed-mg-quiet">{t('dash.manage.source.sync_failed_next')}</p>}
      </>
    )
  } else if (result.kind === 'check') {
    const { writable, detail } = result.body
    tone = writable ? 'ok' : 'bad'
    body = (
      <>
        <strong>{t(writable ? 'dash.manage.source.write_yes' : 'dash.manage.source.write_no')}</strong>
        {writable && source.type === 'git' && <p>{t('dash.manage.source.write_git_caveat')}</p>}
        {writable && source.type === 'path' && <p className="ed-mg-quiet">{t('dash.manage.source.write_path_ok')}</p>}
        {!writable && <p>{t('dash.manage.source.write_no_next')}</p>}
        {detail && <ServerText text={detail} />}
      </>
    )
  } else {
    tone = 'bad'
    body = (
      <>
        <strong>{t('dash.manage.source.check_failed')}</strong>
        {result.code === 'source_busy' ? (
          <>
            <p>{t(errorKey({ code: result.code, status: 502 }))}</p>
            <p><button type="button" className="lx-btn lx-btn--secondary lx-btn--sm ed-btn" onClick={onRetry}>{t('dash.common.retry')}</button></p>
          </>
        ) : <ServerText text={result.message} />}
      </>
    )
  }
  return (
    <div className={`ed-mg-result ed-mg-result--${tone}`} role="status">
      <MIcon name={tone === 'ok' ? 'check_circle' : tone === 'bad' ? 'warning_shape' : 'info'} size={18} />
      <div className="ed-mg-result__body">{body}</div>
      <button type="button" className="ed-iconbtn ed-iconbtn--quiet" onClick={onClose} aria-label={t('dash.common.close')}>
        <MIcon name="close" size={18} />
      </button>
    </div>
  )
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </>
  )
}

function SourceCard({ source, busy, result, onSync, onCheck, onEdit, onDelete, onCloseResult }: {
  source: SourceItem
  busy: Busy | null
  result: Result | undefined
  onSync: () => void
  onCheck: () => void
  onEdit: () => void
  onDelete: () => void
  onCloseResult: () => void
}) {
  const { t } = useTranslation('extended_dashboards')
  const number = useNumber()
  const cfg = source.config
  const builtin = source.name === 'local'
  const isDb = source.type === 'db'
  const writeReason = source.last_error?.startsWith('write check:') ? source.last_error.replace(/^write check:\s*/, '') : null
  const syncError = source.last_error && !writeReason ? source.last_error : null
  const mappingAllowed = isDb || cfg.allow_group_mapping === true

  return (
    <li className="lx-card ed-mg-source">
      <header className="ed-mg-source__head">
        <span className="ed-mg-source__ic"><MIcon name={typeIcon(source.type)} size={20} /></span>
        <h3 className="ed-mg-source__name ed-mono">{source.name}</h3>
        <span className="ed-mg-badge">{t(`dash.manage.source.type_${source.type}`)}</span>
        {builtin && <span className="ed-mg-badge ed-mg-badge--source">{t('dash.manage.source.builtin')}</span>}
      </header>
      <p className="ed-mg-quiet">{t(`dash.manage.source.explain_${source.type}`)}</p>
      <dl className="ed-mg-facts">
        {source.type === 'git' && (
          <>
            <Fact label={t('dash.manage.source.url')}><code className="ed-mg-break">{cfg.url}</code></Fact>
            <Fact label={t('dash.manage.source.branch')}><code>{cfg.branch}</code>{cfg.subdir ? <> · <span className="ed-mg-quiet">{t('dash.manage.source.subdir_in')}</span> <code>{cfg.subdir}</code></> : <> · <span className="ed-mg-quiet">{t('dash.manage.source.subdir_root')}</span></>}</Fact>
            <Fact label={t('dash.manage.source.interval')}>{t('dash.manage.source.interval_value', { count: cfg.interval_minutes ?? 15 })}</Fact>
            <Fact label={t('dash.manage.source.auth')}>
              {t(`dash.manage.source.auth_${cfg.auth_type ?? 'none'}`)}
              {(cfg.auth_type ?? 'none') !== 'none' && <> · {source.has_secret ? <span>{t('dash.manage.source.secret_stored')}</span> : <span className="ed-mg-bad">{t('dash.manage.source.secret_missing')}</span>}</>}
            </Fact>
          </>
        )}
        {source.type === 'path' && <Fact label={t('dash.manage.source.folder')}><code className="ed-mg-break">{cfg.path}</code></Fact>}
        <Fact label={t('dash.manage.source.last_sync')}>
          {isDb ? <span className="ed-mg-quiet">{t('dash.manage.source.never_read')}</span> : source.last_sync_at ? (
            <>
              <Time at={source.last_sync_at} /> · {syncError ? <span className="ed-mg-bad">{t('dash.manage.source.sync_error')}</span> : <span>{t('dash.manage.source.sync_ok')}</span>}
              {syncError && <ServerText text={syncError} />}
            </>
          ) : <span className="ed-mg-quiet">{t('dash.manage.source.not_yet')}</span>}
        </Fact>
        <Fact label={t('dash.manage.source.documents')}><span className="ed-num">{number.format(source.documents)}</span></Fact>
        <Fact label={t('dash.manage.source.writable')}>
          {isDb || source.writable === true ? <span>{t('dash.manage.source.writable_yes')}</span> : source.writable === false ? (
            <>
              <span className="ed-mg-bad">{t('dash.manage.source.writable_no')}</span>
              {writeReason && <ServerText text={writeReason} />}
            </>
          ) : <span className="ed-mg-quiet">{t('dash.manage.source.writable_unknown')}</span>}
        </Fact>
        <Fact label={t('dash.manage.source.mapping_short')}>
          {isDb ? t('dash.manage.source.mapping_always') : mappingAllowed ? t('dash.manage.source.mapping_yes') : t('dash.manage.source.mapping_no')}
        </Fact>
      </dl>

      <div className="ed-mg-source__actions" role="group" aria-label={t('dash.manage.source.actions_for', { name: source.name })}>
        {!isDb && (
          <>
            <BusyButton className="lx-btn lx-btn--secondary ed-btn" icon="sync" busy={busy === 'sync'} disabled={busy !== null} onClick={onSync}>{t('dash.manage.source.sync')}</BusyButton>
            <BusyButton className="lx-btn lx-btn--secondary ed-btn" icon="shield" busy={busy === 'check'} disabled={busy !== null} onClick={onCheck}>{t('dash.manage.source.check')}</BusyButton>
            <button type="button" className="lx-btn lx-btn--secondary ed-btn" disabled={busy !== null} onClick={onEdit}><MIcon name="edit" size={16} />{t('dash.manage.source.edit')}</button>
            <span className="ed-mg-actions__grow" />
            <BusyButton className="lx-btn lx-btn--ghost ed-btn ed-mg-danger" icon="delete" busy={busy === 'delete'} disabled={busy !== null} onClick={onDelete}>{t('dash.manage.source.delete')}</BusyButton>
          </>
        )}
        {isDb && (
          <p className="ed-mg-quiet ed-mg-fixed">
            <MIcon name="lock" size={14} /> {builtin ? t('dash.manage.source.builtin_note') : t('dash.manage.source.db_note')}
          </p>
        )}
      </div>
      {result && <ResultPanel source={source} result={result} onClose={onCloseResult} onRetry={result.kind === 'check_error' ? onCheck : onSync} />}
    </li>
  )
}

export function SourcesTab() {
  const { t } = useTranslation('extended_dashboards')
  const remote = useRemote(async (signal) => dashApi.sources(signal), 'sources-tab')
  const [busy, setBusy] = React.useState<Record<string, Busy | null>>({})
  const [results, setResults] = React.useState<Record<string, Result | undefined>>({})
  const setBusyFor = (name: string, value: Busy | null) => setBusy((b) => ({ ...b, [name]: value }))
  const now = () => Math.floor(Date.now() / 1000)

  const sources = remote.data?.sources
  if (!sources) {
    if (remote.error) return <LoadError error={remote.error} starting={remote.starting} onRetry={remote.reload} />
    return (
      <Skeleton starting={remote.starting}>
        {[0, 1].map((i) => <div key={i} className="ed-skel__card ed-mg-skel__source" />)}
      </Skeleton>
    )
  }

  const sync = async (source: SourceItem) => {
    setBusyFor(source.name, 'sync')
    try {
      const report = await dashApi.syncSource(source.name)
      setResults((r) => ({ ...r, [source.name]: { kind: 'sync', report, at: now() } }))
    } catch (err) {
      const e = toApiError(err)
      setResults((r) => ({ ...r, [source.name]: { kind: 'sync_error', code: e.code, message: e.message === `HTTP ${e.status}` ? '' : e.message, at: now() } }))
    } finally {
      setBusyFor(source.name, null)
      remote.reload()
    }
  }
  const check = async (source: SourceItem) => {
    setBusyFor(source.name, 'check')
    try {
      const body = await dashApi.checkWrite(source.name)
      setResults((r) => ({ ...r, [source.name]: { kind: 'check', body, at: now() } }))
    } catch (err) {
      const e = toApiError(err)
      setResults((r) => ({ ...r, [source.name]: { kind: 'check_error', code: e.code, message: e.message === `HTTP ${e.status}` ? '' : e.message, at: now() } }))
    } finally {
      setBusyFor(source.name, null)
      remote.reload()
    }
  }
  const remove = async (source: SourceItem) => {
    const ok = await confirmAction({
      title: t('dash.manage.source.delete_title', { name: source.name }),
      body: (
        <>
          <p>{t('dash.manage.source.delete_body', { name: source.name, count: source.documents })}</p>
          <p>{t(source.type === 'git' ? 'dash.manage.source.delete_git' : 'dash.manage.source.delete_path')}</p>
          {source.has_secret && <p>{t('dash.manage.source.delete_secret')}</p>}
        </>
      ),
      confirm: t('dash.manage.source.delete_yes'),
      danger: true,
    })
    if (!ok) return
    setBusyFor(source.name, 'delete')
    try {
      const done = await dashApi.deleteSource(source.name)
      showToast({ tone: 'ok', text: t('dash.manage.source.deleted', { name: source.name, count: done.documents_removed }) })
      setResults((r) => ({ ...r, [source.name]: undefined }))
      remote.reload()
    } catch (err) {
      const e = toApiError(err)
      showToast({ tone: 'error', key: errorKey(e), detail: e.message })
    } finally {
      setBusyFor(source.name, null)
    }
  }
  const afterForm = () => {
    remote.reload()
    // The first read runs in the background; look again once it has had a moment.
    window.setTimeout(() => remote.reload(), 3000)
  }
  const add = () => openSheet(<SourceSheet onDone={afterForm} />)
  const edit = (source: SourceItem) => openSheet(<SourceSheet source={source} onDone={afterForm} />)

  return (
    <div className="ed-mg-sources">
      <div className="ed-mg-sources__head">
        <p className="ed-mg-lead">{t('dash.manage.source.lead')}</p>
        <button type="button" className="lx-btn lx-btn--primary ed-btn" onClick={add}><MIcon name="plus" size={16} />{t('dash.manage.source.add_button')}</button>
      </div>
      <ul className={`ed-mg-sourcelist${remote.loading ? ' ed-busy' : ''}`}>
        {sources.map((source) => (
          <SourceCard
            key={source.name}
            source={source}
            busy={busy[source.name] ?? null}
            result={results[source.name]}
            onSync={() => void sync(source)}
            onCheck={() => void check(source)}
            onEdit={() => edit(source)}
            onDelete={() => void remove(source)}
            onCloseResult={() => setResults((r) => ({ ...r, [source.name]: undefined }))}
          />
        ))}
      </ul>
      <PacksSection />
    </div>
  )
}
