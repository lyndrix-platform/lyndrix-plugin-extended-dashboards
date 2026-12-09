// The documents tab: every document of every source, what state it is in, and
// the way into the editor.
import React from 'react'
import { useTranslation } from 'react-i18next'
import { dashApi } from '../api'
import { showToast } from '../uiState'
import type { DashboardSummary, DocListItem, DocProblem, SourceItem } from '../types'
import { toApiError, useRemote } from './hooks'
import { MIcon } from './icons'
import { countErrors } from './issues'
import { isUnsupported } from './names'
import { BusyButton, LoadError, SearchLink, StateBlock, Time, ViewLink, confirmAction, errorKey, useNumber, Skeleton } from './ui'

interface Loaded {
  documents: DocListItem[]
  sources: SourceItem[]
  titles: Map<string, string>
}

async function loadAll(signal: AbortSignal): Promise<Loaded> {
  const [docs, sources, dashboards] = await Promise.all([
    dashApi.documents({}, signal),
    // The source list only adds names, types and write access; the page works without it.
    dashApi.sources(signal).then((body) => body.sources, () => [] as SourceItem[]),
    dashApi.list().then((list) => list, () => [] as DashboardSummary[]),
  ])
  return { documents: docs.documents, sources, titles: new Map(dashboards.map((d) => [d.id, d.title])) }
}

type StateKind = 'valid' | 'rejected' | 'never' | 'duplicate' | 'invalid' | 'problem'

interface Row {
  doc: DocListItem
  state: StateKind
  problem: DocProblem | null
  issueCount: number
  since: number | null
  title: string | null
}

function rowOf(doc: DocListItem, titles: Map<string, string>): Row {
  const problem = doc.problems.find((p) => p.kind === 'duplicate_id') ?? doc.problems.find((p) => p.kind === 'invalid') ?? doc.problems[0] ?? null
  let state: StateKind = 'valid'
  if (problem?.kind === 'duplicate_id') state = 'duplicate'
  else if (problem?.kind === 'invalid') state = 'invalid'
  else if (doc.error && doc.error.length > 0) state = doc.revision > 0 ? 'rejected' : 'never'
  else if (problem) state = 'problem'
  const issues = problem?.issues?.length ? problem.issues : doc.error ?? []
  const issueCount = countErrors(issues) || issues.length
  const since = problem?.since ?? doc.error_at
  return { doc, state, problem, issueCount, since, title: doc.dashboard_id ? titles.get(doc.dashboard_id) ?? null : null }
}

const rank: Record<StateKind, number> = { never: 0, rejected: 0, invalid: 0, duplicate: 0, problem: 0, valid: 1 }

function sourceIcon(type: string | undefined): string {
  return type === 'git' ? 'git' : type === 'path' ? 'folder' : 'database'
}

function StateCell({ row }: { row: Row }) {
  const { t } = useTranslation('extended_dashboards')
  const { state, issueCount, since, doc, problem } = row
  if (state === 'valid') {
    return (
      <div className="ed-mg-state-cell">
        <span className="ed-mg-badge ed-mg-badge--ok"><MIcon name="check" size={13} />{t('dash.manage.docs.state_valid')}</span>
      </div>
    )
  }
  const headline =
    state === 'duplicate' ? t('dash.manage.docs.state_duplicate')
    : state === 'invalid' ? t('dash.manage.docs.state_invalid_now')
    : state === 'never' ? t('dash.manage.docs.state_never', { count: issueCount })
    : state === 'rejected' ? t('dash.manage.docs.state_rejected', { count: issueCount })
    : t('dash.manage.docs.state_problem')
  const explain =
    state === 'duplicate' ? t('dash.manage.docs.explain_duplicate', { id: doc.dashboard_id ?? '' })
    : state === 'invalid' ? t('dash.manage.docs.explain_invalid')
    : state === 'never' ? t('dash.manage.docs.explain_never')
    : state === 'rejected' ? t('dash.manage.docs.explain_rejected', { n: doc.revision })
    : problem?.message ?? ''
  return (
    <div className="ed-mg-state-cell">
      <span className="ed-mg-badge ed-mg-badge--bad"><MIcon name="warning_shape" size={13} />{headline}</span>
      {since ? <span className="ed-mg-quiet">{t('dash.manage.docs.since')} <Time at={since} /></span> : null}
      <span className="ed-mg-quiet ed-mg-explain">{explain}</span>
    </div>
  )
}

export function DocumentsTab() {
  const { t } = useTranslation('extended_dashboards')
  const number = useNumber()
  const remote = useRemote(loadAll, 'documents')
  const [source, setSource] = React.useState('')
  const [query, setQuery] = React.useState('')
  const [onlyProblems, setOnlyProblems] = React.useState(false)
  const [deleting, setDeleting] = React.useState<string | null>(null)

  const data = remote.data
  const rows = React.useMemo(() => (data ? data.documents.map((d) => rowOf(d, data.titles)) : []), [data])
  const sourceByName = React.useMemo(() => new Map((data?.sources ?? []).map((s) => [s.name, s])), [data])
  const sourceNames = React.useMemo(() => [...new Set([...(data?.sources ?? []).map((s) => s.name), ...rows.map((r) => r.doc.source)])], [data, rows])

  const shown = React.useMemo(() => {
    const needle = query.trim().toLowerCase()
    return rows
      .filter((r) => (!source || r.doc.source === source) && (!onlyProblems || r.state !== 'valid'))
      .filter((r) => !needle || [r.doc.path, r.title ?? '', r.doc.dashboard_id ?? ''].some((v) => v.toLowerCase().includes(needle)))
      .sort((a, b) => rank[a.state] - rank[b.state] || a.doc.source.localeCompare(b.doc.source) || a.doc.path.localeCompare(b.doc.path))
  }, [rows, source, query, onlyProblems])

  if (!data) {
    if (remote.error) return <LoadError error={remote.error} starting={remote.starting} onRetry={remote.reload} />
    return (
      <Skeleton starting={remote.starting}>
        <div className="ed-mg-skel__filters"><div className="ed-skel__bar" /><div className="ed-skel__bar" /></div>
        {[0, 1, 2, 3].map((i) => <div key={i} className="ed-skel__card ed-mg-skel__row" />)}
      </Skeleton>
    )
  }

  const problems = rows.filter((r) => r.state !== 'valid').length
  const remove = async (row: Row) => {
    const { doc } = row
    const type = sourceByName.get(doc.source)?.type
    const ok = await confirmAction({
      title: t('dash.manage.delete.title', { path: doc.path }),
      body: (
        <>
          <p>{t(isUnsupported(doc) ? 'dash.manage.delete.body_unsupported' : 'dash.manage.delete.body', { path: doc.path, source: doc.source })}</p>
          <p>{t(type === 'git' ? 'dash.manage.delete.body_git' : type === 'path' ? 'dash.manage.delete.body_path' : 'dash.manage.delete.body_db')}</p>
        </>
      ),
      confirm: t('dash.manage.delete.yes'),
      danger: true,
    })
    if (!ok) return
    const id = `${doc.source}/${doc.path}`
    setDeleting(id)
    try {
      await dashApi.deleteDocument(doc.source, doc.path, doc.revision)
      showToast({ tone: 'ok', text: t('dash.manage.delete.done', { path: doc.path }) })
      remote.reload()
    } catch (err) {
      const e = toApiError(err)
      showToast({ tone: 'error', key: e.code === 'conflict' ? 'dash.manage.docs.delete_conflict' : errorKey(e), detail: e.code === 'conflict' ? undefined : e.status === 502 && typeof e.detail === 'string' ? e.detail : undefined })
      if (e.code === 'conflict') remote.reload()
    } finally {
      setDeleting(null)
    }
  }

  if (data.documents.length === 0) {
    return (
      <StateBlock icon="description" title={t('dash.manage.docs.empty_title')}>
        <p>{t('dash.manage.docs.empty_body')}</p>
        <ViewLink view={{ page: 'new' }} className="lx-btn lx-btn--primary ed-btn"><MIcon name="plus" size={16} />{t('dash.manage.docs.new')}</ViewLink>
      </StateBlock>
    )
  }

  return (
    <div className="ed-mg-docs">
      <div className="ed-mg-toolbar">
        <div className="ed-mg-filter">
          <label className="lx-label" htmlFor="ed-mg-q">{t('dash.manage.docs.search')}</label>
          <input id="ed-mg-q" className="lx-input" type="search" value={query} placeholder={t('dash.manage.docs.search_placeholder')} onChange={(e) => setQuery(e.target.value)} />
        </div>
        <div className="ed-mg-filter">
          <label className="lx-label" htmlFor="ed-mg-src">{t('dash.manage.docs.source')}</label>
          <select id="ed-mg-src" className="lx-select" value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="">{t('dash.manage.docs.all_sources')}</option>
            {sourceNames.map((name) => <option key={name} value={name}>{name}</option>)}
          </select>
        </div>
        <label className="ed-mg-check ed-mg-filter--check">
          <input type="checkbox" checked={onlyProblems} onChange={(e) => setOnlyProblems(e.target.checked)} />
          <span>{t('dash.manage.docs.only_problems')}</span>
        </label>
      </div>
      <p className={`ed-mg-summary${remote.loading ? ' ed-busy' : ''}`} aria-live="polite">
        {t('dash.manage.docs.count', { count: rows.length, formatted: number.format(rows.length) })}
        {problems > 0 && <> · <strong className="ed-mg-bad">{t('dash.manage.docs.with_problems', { count: problems })}</strong></>}
        {shown.length !== rows.length && <> · {t('dash.manage.docs.shown', { count: shown.length })}</>}
        {remote.error && <> · <span className="ed-mg-bad">{t('dash.manage.docs.stale')}</span> <button type="button" className="ed-mg-linkbtn" onClick={remote.reload}>{t('dash.common.retry')}</button></>}
      </p>
      {shown.length === 0 ? (
        <StateBlock icon="search" title={t('dash.manage.docs.no_match_title')}>
          <p>{t('dash.manage.docs.no_match_body')}</p>
          <button type="button" className="lx-btn lx-btn--secondary ed-btn" onClick={() => { setQuery(''); setSource(''); setOnlyProblems(false) }}>{t('dash.manage.docs.reset')}</button>
        </StateBlock>
      ) : (
        <ul className={`ed-mg-list${remote.loading ? ' ed-busy' : ''}`}>
          {shown.map((row) => {
            const { doc } = row
            const info = sourceByName.get(doc.source)
            const id = `${doc.source}/${doc.path}`
            const canOpen = doc.kind === 'dashboard' && doc.dashboard_id && row.state !== 'duplicate' && row.state !== 'invalid' && row.state !== 'never'
            const readOnly = info ? info.writable === false : false
            // A configuration of the old wall view: shown, not edited, and the only thing left to do is delete it.
            const unsupported = isUnsupported(doc)
            const viewOnly = readOnly || unsupported
            return (
              <li key={id} className={`lx-card ed-mg-row${row.state !== 'valid' ? ' ed-mg-row--bad' : ''}`}>
                <div className="ed-mg-row__main">
                  <div className="ed-mg-row__title">
                    <ViewLink view={{ page: 'editor', source: doc.source, path: doc.path }} className="ed-mg-row__name">
                      {unsupported ? doc.path : row.title ?? doc.path}
                    </ViewLink>
                    <span className="ed-mg-badge">{t(doc.kind === 'access' ? 'dash.manage.kind.access' : doc.kind === 'legacy' ? 'dash.manage.kind.legacy' : 'dash.manage.kind.dashboard')}</span>
                    {unsupported && <span className="ed-mg-badge ed-mg-badge--unsupported" title={t('dash.manage.docs.unsupported_title')}><MIcon name="warning_shape" size={12} />{t('dash.manage.docs.unsupported')}</span>}
                    {readOnly && <span className="ed-mg-badge" title={t('dash.manage.docs.readonly_title')}><MIcon name="lock" size={12} />{t('dash.manage.docs.readonly')}</span>}
                  </div>
                  <p className="ed-mg-row__path">
                    {!unsupported && row.title && <code>{doc.path}</code>}
                    {!unsupported && doc.dashboard_id && <span>{t('dash.manage.docs.id')} <code>{doc.dashboard_id}</code></span>}
                  </p>
                </div>
                <div className="ed-mg-row__source">
                  <span className="ed-mg-badge ed-mg-badge--source"><MIcon name={sourceIcon(info?.type)} size={13} />{doc.source}</span>
                  {info && <span className="ed-mg-quiet">{t(`dash.manage.source.type_${info.type}`)}</span>}
                </div>
                <div className="ed-mg-row__changed">
                  <Time at={doc.updated_at} />
                  {doc.updated_by && <span className="ed-mg-quiet ed-clip" title={doc.updated_by}>{doc.updated_by}</span>}
                </div>
                {/* Nothing checks such a document any more: "valid" would promise too much. */}
                {unsupported ? <div className="ed-mg-state-cell" /> : <StateCell row={row} />}
                <div className="ed-mg-row__actions">
                  <ViewLink view={{ page: 'editor', source: doc.source, path: doc.path }} className="lx-btn lx-btn--secondary lx-btn--sm ed-btn" aria-label={t(viewOnly ? 'dash.manage.docs.view_file' : 'dash.manage.docs.edit_file', { path: doc.path })}>
                    <MIcon name={viewOnly ? 'preview' : 'edit'} size={15} />{t(viewOnly ? 'dash.manage.docs.view' : 'dash.manage.docs.edit')}
                  </ViewLink>
                  {canOpen && (
                    <SearchLink search={`?dashboard=${encodeURIComponent(doc.dashboard_id as string)}`} className="lx-btn lx-btn--ghost lx-btn--sm ed-btn" >
                      <MIcon name="open" size={15} />{t('dash.manage.docs.open')}
                    </SearchLink>
                  )}
                  <BusyButton
                    className="ed-iconbtn ed-mg-danger"
                    busy={deleting === id}
                    disabled={readOnly}
                    title={readOnly ? t('dash.manage.docs.readonly_title') : t('dash.manage.delete.button')}
                    aria-label={t('dash.manage.delete.file', { path: doc.path })}
                    onClick={() => void remove(row)}
                  >
                    {deleting === id ? null : <MIcon name="delete" size={18} />}
                  </BusyButton>
                </div>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
