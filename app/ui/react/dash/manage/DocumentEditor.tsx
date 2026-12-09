// One document in the editor: loading, validating while typing, saving with
// every outcome handled, conflicts, revisions and delete. Used for documents of
// any source, for a new document (a draft) and for the access.yaml.
import React from 'react'
import { useTranslation } from 'react-i18next'
import { TOKEN_KEY, dashApi, setUnauthorizedHandler } from '../api'
import { navigatePath, navigateSearch, setNavigationGuard } from '../location'
import type { DocBody, DocIssue, SaveBody, SourceItem, ValidateBody } from '../types'
import { showToast } from '../uiState'
import { changedBlock } from './diff'
import { toApiError, useNow, useRemote } from './hooks'
import { DocFlow, baseOf } from './docFlow'
import type { Conflict, SaveFailure, SaveOutcome } from './docFlow'
import { isReadOnly, rejectedState, writeState } from './docState'
import { IssueText } from './IssueText'
import { IssuesPanel } from './IssuesPanel'
import { countErrors, readIssues } from './issues'
import { MIcon } from './icons'
import { formatBytes } from './relTime'
import { dropUnsaved, keepUnsaved, readUnsaved } from './unsaved'
import { RevisionsPanel } from './RevisionsPanel'
import { BusyButton, LoadError, SearchLink, StateBlock, Time, ViewLink, confirmAction, errorKey, Skeleton } from './ui'
import { YamlEditor } from './YamlEditor'
import type { YamlEditorHandle } from './YamlEditor'

const MAX_BYTES = 128 * 1024
const VALIDATE_DELAY = 400

interface Check {
  forText: string
  issues: DocIssue[]
  summary: ValidateBody['summary']
}

const storedOf = (doc: DocBody) => ({ issues: doc.error && doc.error.length > 0 ? readIssues(doc.error) : [], text: typeof doc.rejected_content === 'string' ? doc.rejected_content : null })

export interface DocumentEditorProps {
  source: string
  path: string
  kind: 'dashboard' | 'access'
  /** reads the stored document (also used to refresh it after a save); omitted for a draft */
  load?: (signal?: AbortSignal) => Promise<DocBody>
  save: (text: string, expectedRevision: number) => Promise<SaveBody>
  /** a document that is not stored yet, starting from this text */
  draft?: string
  /** extra panels above the problems panel (the access tab's registration) */
  aside?: React.ReactNode
  /** after a successful save of a draft the address of the stored document is opened */
  onCreated?: () => void
  onSaved?: () => void
  /** given: the editor offers "delete"; called after the document is gone */
  onDeleted?: () => void
  back?: React.ReactNode
  /** hide the title row's path (the access tab has its own heading) */
  compactTitle?: boolean
}

export function DocumentEditor(props: DocumentEditorProps) {
  const { t } = useTranslation('extended_dashboards')
  const { load, draft, source, path, kind } = props
  const key = `${source}/${path}/${draft !== undefined ? 'draft' : 'stored'}`
  const remote = useRemote<DocBody>((signal) => (load ? load(signal) : Promise.reject(new Error('draft'))), draft !== undefined ? `draft:${key}` : key)
  const [adopted, setAdopted] = React.useState<{ doc: DocBody; epoch: number } | null>(null)

  if (draft !== undefined) {
    const doc: DocBody = {
      source, path, kind, dashboard_id: null, content: draft, revision: 0, content_hash: null, error: null, error_at: null,
      updated_at: null, updated_by: '', writable: true, editable: true, has_history: false,
    }
    return <Session key={key} {...props} initial={doc} isDraft epochDoc={doc} adopt={() => undefined} />
  }
  const doc = adopted?.doc ?? remote.data
  if (!doc) {
    if (remote.error?.status === 404) {
      return (
        <StateBlock icon="description" title={t('dash.manage.editor.missing_title')}>
          <p>{t('dash.manage.editor.missing_body', { path, source })}</p>
          <div className="ed-mg-actions ed-mg-actions--center">
            <ViewLink view={{ page: 'tab', tab: 'documents' }} className="lx-btn lx-btn--primary ed-btn">{t('dash.manage.editor.to_documents')}</ViewLink>
          </div>
        </StateBlock>
      )
    }
    if (remote.error) {
      return (
        <LoadError
          error={remote.error}
          starting={remote.starting}
          onRetry={remote.reload}
          back={remote.error.status === 404 ? undefined : props.back}
        />
      )
    }
    return <EditorSkeleton starting={remote.starting} />
  }
  return <Session key={`${key}#${adopted?.epoch ?? 0}`} {...props} initial={doc} epochDoc={doc} adopt={(next) => setAdopted({ doc: next, epoch: (adopted?.epoch ?? 0) + 1 })} />
}

function EditorSkeleton({ starting }: { starting: boolean }) {
  return (
    <Skeleton starting={starting}>
      <div className="ed-skel__bar" />
      <div className="ed-mg-edgrid">
        <div className="ed-skel__card ed-mg-skel__editor" />
        <div className="ed-skel__card ed-mg-skel__side" />
      </div>
    </Skeleton>
  )
}

const utf8Length = (text: string): number => new TextEncoder().encode(text).length

interface SessionProps extends DocumentEditorProps {
  initial: DocBody
  epochDoc: DocBody
  isDraft?: boolean
  /** start over with this server document (after "load current" or a restore) */
  adopt: (doc: DocBody) => void
}

function Session(props: SessionProps) {
  const { t, i18n } = useTranslation('extended_dashboards')
  const { source, path, kind, load, isDraft, initial, adopt, aside, onSaved, onDeleted, onCreated, back, compactTitle } = props
  useNow()

  // A document whose latest text was refused opens on that text (the stored issues
  // belong to it); `origin` says which text the editor was filled from.
  const startRejected = rejectedState(initial) === 'text'
  const [origin, setOrigin] = React.useState<'valid' | 'rejected'>(startRejected ? 'rejected' : 'valid')
  // Text, base, save and conflict live in the flow (docFlow.ts); this component renders them.
  const propsRef = React.useRef(props)
  propsRef.current = props
  const [flow] = React.useState(() => new DocFlow(
    {
      save: (t, expected) => propsRef.current.save(t, expected),
      load: load ? () => (propsRef.current.load as NonNullable<DocumentEditorProps['load']>)() : undefined,
    },
    startRejected ? (initial.rejected_content as string) : initial.content,
    baseOf(initial),
  ))
  const { text, base, saving, failure, refused, conflict } = React.useSyncExternalStore(flow.subscribe, flow.getState)
  const setText = flow.setText.bind(flow)
  const setFailure = flow.setFailure.bind(flow)
  // What the source refused last: its text (when the server has it) and the issues stored with it.
  const [stored, setStored] = React.useState(() => storedOf(initial))
  const [meta, setMeta] = React.useState({ writable: initial.writable, editable: initial.editable, hasHistory: initial.has_history, dashboardId: initial.dashboard_id })
  const [savedWarnings, setSavedWarnings] = React.useState<DocIssue[]>([])
  const [refetching, setRefetching] = React.useState(false)
  const [viewing, setViewing] = React.useState<{ revision: number; text: string; by: string; at: number | null } | null>(null)
  const [loadingView, setLoadingView] = React.useState<number | null>(null)
  const [restoring, setRestoring] = React.useState(false)
  const [deleting, setDeleting] = React.useState(false)
  // The session ran out while there was unsaved text: the text stays, nothing redirects.
  const [expired, setExpired] = React.useState(false)
  // A copy kept by an earlier expired session of this document, offered once.
  const [offer, setOffer] = React.useState(() => readUnsaved(source, path))
  const editor = React.useRef<YamlEditorHandle>(null)
  const mounted = React.useRef(true)
  React.useEffect(() => () => { mounted.current = false }, [])

  // Unchanged rejected text is not "unsaved": what it is compared with is the text it came from.
  const reference = origin === 'rejected' && stored.text !== null ? stored.text : base.text
  const dirty = text !== reference
  const dirtyRef = React.useRef(dirty)
  dirtyRef.current = dirty
  const locked = isReadOnly(meta.writable) || !meta.editable
  const onRejected = origin === 'rejected' && stored.text !== null
  const rejectedUnchanged = onRejected && text === stored.text

  // ── The source (type, why it is read-only): optional, never blocks ──
  const sources = useRemote<SourceItem[]>(async (signal) => (await dashApi.sources(signal)).sources, 'sources')
  const sourceInfo = sources.data?.find((s) => s.name === source) ?? null

  // ── Validation: 400 ms after the last keystroke, stale requests cancelled ──
  const [check, setCheck] = React.useState<Check | null>(null)
  const [checking, setChecking] = React.useState(true)
  const [unreachable, setUnreachable] = React.useState(false)
  const [recheck, setRecheck] = React.useState(0)
  const first = React.useRef(true)
  React.useEffect(() => {
    if (!meta.editable || expired) {
      setChecking(false)
      return
    }
    setChecking(true)
    const controller = new AbortController()
    const delay = first.current ? 0 : VALIDATE_DELAY
    first.current = false
    const timer = setTimeout(() => {
      dashApi.validate({ text, path, source }, controller.signal).then(
        (res) => {
          if (controller.signal.aborted) return
          setCheck({ forText: text, issues: readIssues(res.issues), summary: res.summary ?? {} })
          setUnreachable(false)
          setChecking(false)
        },
        (err) => {
          if (controller.signal.aborted) return
          const e = toApiError(err)
          setUnreachable(true)
          setChecking(false)
          if (e.status === 403) setFailure({ kind: 'forbidden' })
        },
      )
    }, delay)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [text, path, source, meta.editable, recheck, expired])

  const currentCheck = check?.forText === text
  // Until the check of the rejected text is back, the stored issues are the right ones for it.
  const shownIssues: DocIssue[] = currentCheck ? check.issues
    : refused && refused.forText === text ? refused.issues
    : rejectedUnchanged && stored.issues.length > 0 ? stored.issues
    : check?.issues ?? refused?.issues ?? []
  const errorCount = currentCheck ? countErrors(check.issues) : 0
  const phase: 'idle' | 'pending' | 'done' | 'unreachable' = (unreachable || expired) && !currentCheck ? 'unreachable' : checking || !currentCheck ? 'pending' : 'done'

  // ── Leaving with unsaved changes ──
  const ownSearch = React.useRef(window.location.search)
  const asking = React.useRef(false)
  React.useEffect(() => {
    const release = setNavigationGuard((next, origin) => {
      if (!dirtyRef.current || next === ownSearch.current) return false
      // A back/forward press already changed the address: put it back until the user has answered.
      if (origin === 'pop') window.history.pushState(window.history.state, '', `${window.location.pathname}${ownSearch.current}${window.location.hash}`)
      if (!asking.current) {
        asking.current = true
        void confirmAction({
          title: t('dash.manage.leave.title'),
          body: <p>{t('dash.manage.leave.body', { path })}</p>,
          confirm: t('dash.manage.leave.yes'),
          cancel: t('dash.manage.leave.no'),
          danger: true,
        }).then((ok) => {
          asking.current = false
          if (ok) {
            dirtyRef.current = false
            navigateSearch(next, origin === 'replace' ? 'replace' : 'push', true)
          }
        })
      }
      return true
    })
    const onUnload = (event: BeforeUnloadEvent) => {
      if (!dirtyRef.current) return
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', onUnload)
    return () => {
      release()
      window.removeEventListener('beforeunload', onUnload)
    }
  }, [path, t])

  // ── Session expiry (a 401 while there is unsaved text) ──
  React.useEffect(() => setUnauthorizedHandler(() => {
    if (!dirtyRef.current) return false
    setExpired(true)
    return true
  }), [])
  React.useEffect(() => {
    if (expired) keepUnsaved(source, path, { text, revision: base.revision, hash: base.hash, at: Math.floor(Date.now() / 1000) })
  }, [expired, text, source, path, base.revision, base.hash])
  // A kept copy that equals what is stored anyway is not worth offering.
  React.useEffect(() => {
    if (offer && offer.text === reference) {
      dropUnsaved(source, path)
      setOffer(null)
    }
  }, [offer, reference, source, path])
  const retrySession = () => {
    setExpired(false)
    setRecheck((n) => n + 1)
  }
  const toLogin = () => {
    localStorage.removeItem(TOKEN_KEY)
    navigatePath('/login')
  }
  const restoreOffer = () => {
    if (!offer) return
    flow.restoreText(offer.text, { revision: offer.revision, hash: offer.hash }, initial)
    setOffer(null)
  }
  const discardOffer = () => {
    dropUnsaved(source, path)
    setOffer(null)
  }

  // ── Revisions ──
  const revisions = useRemote(
    async (signal) => (meta.hasHistory && !isDraft ? dashApi.revisions(source, path, signal) : []),
    `rev/${source}/${path}/${meta.hasHistory}`,
  )

  // ── Save ──
  const blockedByErrors = currentCheck && errorCount > 0
  const size = React.useMemo(() => utf8Length(text), [text])
  const tooBig = size > MAX_BYTES
  const needsConflictChoice = conflict !== null && !conflict.compare && !conflict.gone
  const canSave = !expired && !locked && !saving && !restoring && !deleting && (isDraft || dirty || onRejected || conflict?.gone === true) && !needsConflictChoice && !blockedByErrors && !tooBig && !viewing

  // What the editor does after the flow reported an outcome of any call (save, restore, delete).
  const afterOutcome = React.useCallback((o: SaveOutcome) => {
    if (o.kind === 'failed' && o.failure.kind === 'readonly') setMeta((m) => ({ ...m, writable: false }))
    if (o.kind === 'conflict') void o.followUp.then(() => { if (mounted.current) revisions.reload() })
  }, [revisions])

  const doSave = React.useCallback(async () => {
    if (expired) return
    if (conflict?.compare && conflict.server) {
      const ok = await confirmAction({
        title: t('dash.manage.save.overwrite_title', { n: conflict.server.revision }),
        body: <p>{t('dash.manage.save.overwrite_body', { n: conflict.server.revision, by: conflict.server.updated_by || '–' })}</p>,
        confirm: t('dash.manage.save.overwrite_yes'),
        danger: true,
      })
      if (!ok) return
    }
    setSavedWarnings([])
    const outcome = await flow.save()
    if (!mounted.current) return
    if (outcome.kind === 'saved') {
      const res = outcome.res
      dropUnsaved(source, path)
      setExpired(false)
      setOrigin('valid')
      setStored({ issues: [], text: null })
      setMeta((m) => ({ ...m, writable: true }))
      setSavedWarnings(readIssues(res.warnings))
      showToast({ tone: 'ok', text: res.status === 'unchanged' ? t('dash.manage.save.unchanged') : t('dash.manage.save.saved', { path }) })
      revisions.reload()
      onSaved?.()
      if (isDraft) {
        dirtyRef.current = false
        onCreated?.()
      }
      // The read after the save only adds metadata; a foreign revision it finds opens the conflict choices.
      void outcome.followUp.then((fresh) => {
        if (!mounted.current) return
        if (fresh) {
          setMeta((m) => ({ ...m, dashboardId: fresh.dashboard_id }))
          setStored(storedOf(fresh))
        } else revisions.reload()
      })
      return
    }
    afterOutcome(outcome)
  }, [expired, conflict, flow, t, source, path, revisions, onSaved, isDraft, onCreated, afterOutcome])
  const saveRef = React.useRef(doSave)
  saveRef.current = doSave

  // ── Actions ──
  const loadCurrent = async () => {
    const server = conflict?.server
    if (!server) return
    if (dirty && !(await confirmAction({
      title: t('dash.manage.conflict.discard_title'),
      body: <p>{t('dash.manage.conflict.discard_body', { path })}</p>,
      confirm: t('dash.manage.conflict.discard_yes'),
      danger: true,
    }))) return
    dirtyRef.current = false
    flow.takeTheirs()
    dropUnsaved(source, path)
    adopt(server)
  }

  const keepMine = () => flow.keepMine()

  const copyText = async () => {
    try {
      await navigator.clipboard.writeText(text)
      showToast({ tone: 'ok', text: t('dash.manage.copy.done') })
    } catch {
      showToast({ tone: 'error', text: t('dash.manage.copy.failed') })
    }
  }

  const view = async (revision: number) => {
    if (viewing?.revision === revision) {
      setViewing(null)
      return
    }
    setLoadingView(revision)
    try {
      const body = await dashApi.revision(source, path, revision)
      if (mounted.current) setViewing({ revision, text: body.content, by: body.updated_by, at: body.updated_at })
    } catch (err) {
      showToast({ tone: 'error', key: errorKey(toApiError(err)) })
    } finally {
      if (mounted.current) setLoadingView(null)
    }
  }

  const restore = async (revision: number) => {
    const row = revisions.data?.find((r) => r.revision === revision)
    const ok = await confirmAction({
      title: t('dash.manage.revisions.restore_title', { n: revision }),
      body: (
        <>
          <p>{t('dash.manage.revisions.restore_body', { n: revision, path })}</p>
          {dirty && <p>{t('dash.manage.revisions.restore_dirty')}</p>}
          {row && <p className="ed-mg-quiet">{t('dash.manage.revisions.restore_note')}</p>}
        </>
      ),
      confirm: t('dash.manage.revisions.restore_yes'),
    })
    if (!ok) return
    setRestoring(true)
    setFailure(null)
    try {
      await dashApi.restoreRevision(source, path, revision, base.revision)
      if (!mounted.current || !load) return
      showToast({ tone: 'ok', text: t('dash.manage.revisions.restored', { n: revision }) })
      dirtyRef.current = false
      adopt(await load())
    } catch (err) {
      if (mounted.current) afterOutcome(flow.failWith(err))
    } finally {
      if (mounted.current) setRestoring(false)
    }
  }

  const remove = async () => {
    const detail = sourceInfo?.type === 'git' ? 'dash.manage.delete.body_git' : sourceInfo?.type === 'path' ? 'dash.manage.delete.body_path' : 'dash.manage.delete.body_db'
    const ok = await confirmAction({
      title: t('dash.manage.delete.title', { path }),
      body: (
        <>
          <p>{t('dash.manage.delete.body', { path, source })}</p>
          <p>{t(detail)}</p>
        </>
      ),
      confirm: t('dash.manage.delete.yes'),
      danger: true,
    })
    if (!ok) return
    setDeleting(true)
    setFailure(null)
    try {
      await dashApi.deleteDocument(source, path, base.revision)
      showToast({ tone: 'ok', text: t('dash.manage.delete.done', { path }) })
      dropUnsaved(source, path)
      dirtyRef.current = false
      onDeleted?.()
    } catch (err) {
      if (mounted.current) afterOutcome(flow.failWith(err))
    } finally {
      if (mounted.current) setDeleting(false)
    }
  }

  // Switch between the valid revision and the refused text the source delivered.
  const switchTo = async (target: 'valid' | 'rejected') => {
    if (target === origin) return
    if (dirty && !(await confirmAction({
      title: t('dash.manage.rejected.switch_title'),
      body: <p>{t('dash.manage.rejected.switch_body', { path })}</p>,
      confirm: t('dash.manage.rejected.switch_yes'),
      danger: true,
    }))) return
    setText(target === 'rejected' && stored.text !== null ? stored.text : base.text)
    setOrigin(target)
    setFailure(null)
    flow.clearRefused()
    setSavedWarnings([])
  }

  // The refused text is gone (or the server never sent it): read the source again.
  const refetch = async () => {
    setRefetching(true)
    try {
      await dashApi.syncSource(source)
      if (!mounted.current || !load) return
      const fresh = await load()
      if (!mounted.current) return
      if (dirty) {
        setStored(storedOf(fresh))
        showToast({ tone: 'ok', text: t('dash.manage.rejected.refetched_dirty') })
        return
      }
      showToast({ tone: 'ok', text: t('dash.manage.rejected.refetched') })
      dirtyRef.current = false
      adopt(fresh)
    } catch (err) {
      showToast({ tone: 'error', key: errorKey(toApiError(err)) })
    } finally {
      if (mounted.current) setRefetching(false)
    }
  }

  const jump = (issue: DocIssue) => {
    if (viewing) setViewing(null)
    // After the view switched back the editor is mounted again.
    window.requestAnimationFrame(() => editor.current?.goto(issue.line ?? 1, issue.column))
  }

  // ── Derived display ──
  const canRefetch = sourceInfo ? sourceInfo.type !== 'db' : source !== 'local'
  const diff = conflict?.compare && conflict.server ? changedBlock(text, conflict.server.content) : null
  const showCompare = !!(conflict?.compare && conflict.server)
  const stateBadge = isDraft ? (
    <span className="ed-mg-badge ed-mg-badge--new">{t('dash.manage.editor.state_new')}</span>
  ) : dirty ? (
    <span className="ed-mg-badge ed-mg-badge--dirty"><span className="ed-mg-dot" aria-hidden="true" />{t('dash.manage.editor.state_dirty')}</span>
  ) : onRejected ? (
    <span className="ed-mg-badge ed-mg-badge--bad"><MIcon name="warning_shape" size={13} />{t('dash.manage.editor.state_rejected')}</span>
  ) : base.revision > 0 ? (
    <span className="ed-mg-badge ed-mg-badge--ok"><MIcon name="check" size={13} />{t('dash.manage.editor.state_saved', { n: base.revision })}</span>
  ) : null

  const saveLabel = saving ? t('dash.manage.save.saving') : conflict?.compare ? t('dash.manage.save.overwrite') : isDraft ? t('dash.manage.save.create') : t('dash.manage.save.save')
  const whySaveBlocked =
    locked ? null
    : blockedByErrors ? t('dash.manage.save.blocked_errors', { count: errorCount })
    : tooBig ? t('dash.manage.save.blocked_size')
    : expired ? t('dash.manage.session.blocked')
    : needsConflictChoice ? t('dash.manage.save.blocked_conflict')
    : viewing ? t('dash.manage.save.blocked_viewing')
    : !isDraft && !dirty && !onRejected ? t('dash.manage.save.blocked_clean')
    : null

  return (
    <div className="ed-mg-editorpage">
      {!compactTitle && (
        <header className="ed-mg-edhead">
          <div className="ed-mg-edhead__top">
            {back}
            <h1 className="ed-mg-edhead__title ed-mono" title={`${source}/${path}`}>{path}</h1>
            <span className="ed-mg-badge ed-mg-badge--source">
              <MIcon name={sourceInfo?.type === 'git' ? 'git' : sourceInfo?.type === 'path' ? 'folder' : 'database'} size={13} />
              {source}
            </span>
            <span className="ed-mg-badge">{t(!meta.editable ? 'dash.manage.kind.legacy' : kind === 'access' ? 'dash.manage.kind.access' : 'dash.manage.kind.dashboard')}</span>
            {stateBadge}
          </div>
          <p className="ed-mg-quiet">
            {isDraft ? t('dash.manage.editor.draft_note', { source }) : (
              <>
                {t('dash.manage.editor.changed')} <Time at={base.updatedAt} />
                {base.updatedBy ? ` · ${base.updatedBy}` : ''}
              </>
            )}
          </p>
        </header>
      )}
      {compactTitle && <div className="ed-mg-edhead__state">{stateBadge}<span className="ed-mg-quiet">{!isDraft && base.updatedAt ? <>{t('dash.manage.editor.changed')} <Time at={base.updatedAt} />{base.updatedBy ? ` · ${base.updatedBy}` : ''}</> : null}</span></div>}

      <div className="ed-mg-banners">
        {expired && (
          <Banner tone="error" icon="lock" title={t('dash.manage.session.title')}>
            <p>{t('dash.manage.session.body')}</p>
            <div className="ed-mg-banner__actions">
              <button type="button" className="lx-btn lx-btn--primary ed-btn" onClick={toLogin}>{t('dash.manage.session.login')}</button>
              <button type="button" className="lx-btn lx-btn--secondary ed-btn" onClick={retrySession}>{t('dash.manage.session.retry')}</button>
              <button type="button" className="lx-btn lx-btn--ghost ed-btn" onClick={() => void copyText()}>{t('dash.manage.copy.button')}</button>
            </div>
          </Banner>
        )}
        {offer && !expired && (
          <Banner tone="info" icon="restore" title={t('dash.manage.session.restore_title', { path })}>
            <p>{t('dash.manage.session.restore_body')} <Time at={offer.at} /></p>
            <div className="ed-mg-banner__actions">
              <button type="button" className="lx-btn lx-btn--primary ed-btn" onClick={restoreOffer}>{t('dash.manage.session.restore')}</button>
              <button type="button" className="lx-btn lx-btn--ghost ed-btn" onClick={discardOffer}>{t('dash.manage.session.discard')}</button>
            </div>
          </Banner>
        )}
        {!meta.editable && (
          <Banner tone="info" icon="lock" title={t('dash.manage.banner.not_editable_title')}>{t('dash.manage.banner.not_editable')}</Banner>
        )}
        {meta.editable && isReadOnly(meta.writable) && (
          <Banner tone="info" icon="lock" title={t('dash.manage.banner.readonly_title')}>
            <p>{t('dash.manage.banner.readonly', { source })}</p>
            {sourceInfo?.last_error?.startsWith('write check:') && <p className="ed-mg-quiet ed-mg-reason">{sourceInfo.last_error.replace(/^write check:\s*/, '')}</p>}
            <p><ViewLink view={{ page: 'tab', tab: 'sources' }} className="ed-mg-link">{t('dash.manage.banner.readonly_next')}</ViewLink></p>
          </Banner>
        )}
        {meta.editable && !isDraft && writeState(meta.writable) === 'unknown' && (
          <p className="ed-mg-writehint">
            <MIcon name="info" size={14} />
            <span>
              {t('dash.manage.banner.writable_unknown')}{' '}
              <ViewLink view={{ page: 'tab', tab: 'sources' }} className="ed-mg-link">{t('dash.manage.banner.writable_unknown_next')}</ViewLink>
            </span>
          </p>
        )}
        {stored.issues.length > 0 && (
          <Banner tone="warn" icon="warning" title={t('dash.manage.banner.rejected_title', { count: countErrors(stored.issues) || stored.issues.length })}>
            <p>{base.revision > 0 ? t('dash.manage.banner.rejected_served', { n: base.revision }) : t('dash.manage.banner.rejected_never')}</p>
            {stored.text !== null ? (
              !onRejected && <p className="ed-mg-quiet">{t('dash.manage.banner.rejected_lines')}</p>
            ) : (
              <>
                <p><strong>{t('dash.manage.rejected.unavailable')}.</strong> {t('dash.manage.rejected.unavailable_body')}</p>
                <p className="ed-mg-quiet">{t('dash.manage.banner.rejected_lines')}</p>
              </>
            )}
            {((stored.text !== null && base.revision > 0 && !conflict) || (stored.text === null && canRefetch)) && (
              <div className="ed-mg-banner__actions">
                {stored.text !== null && base.revision > 0 && !conflict && (
                  <button type="button" className="lx-btn lx-btn--secondary ed-btn" onClick={() => void switchTo(origin === 'rejected' ? 'valid' : 'rejected')}>
                    {origin === 'rejected' ? t('dash.manage.rejected.switch_valid', { n: base.revision }) : t('dash.manage.rejected.switch_rejected')}
                  </button>
                )}
                {stored.text === null && canRefetch && (
                  <BusyButton className="lx-btn lx-btn--secondary ed-btn" icon="sync" busy={refetching} onClick={() => void refetch()}>
                    {refetching ? t('dash.manage.rejected.refetching') : t('dash.manage.rejected.refetch')}
                  </BusyButton>
                )}
              </div>
            )}
            <details className="ed-mg-details">
              <summary>{t('dash.manage.banner.rejected_show')}</summary>
              <ul className="ed-mg-plain">
                {stored.issues.slice(0, 20).map((issue, i) => (
                  <li key={i}>
                    {issue.line != null && <span className="ed-num">{issue.line}:{issue.column ?? 1} </span>}
                    <IssueText issue={issue} className="ed-mg-issue__headline" />
                  </li>
                ))}
              </ul>
            </details>
          </Banner>
        )}
        {conflict && <ConflictBanner conflict={conflict} onLoad={() => void loadCurrent()} onKeep={keepMine} onRetry={() => void flow.reloadServer()} onCopy={() => void copyText()} />}
        {failure && failure.kind !== 'invalid' && failure.kind !== 'unauthorized' && (
          <FailureBanner failure={failure} onRetry={() => void saveRef.current()} onDismiss={() => setFailure(null)} />
        )}
        {savedWarnings.length > 0 && (
          <Banner tone="warn" icon="warning" title={t('dash.manage.save.warnings_title', { count: savedWarnings.length })}>
            <p>{t('dash.manage.save.warnings_body')}</p>
            <ul className="ed-mg-plain">
              {savedWarnings.slice(0, 20).map((issue, i) => (
                <li key={i}>
                  {issue.line != null && <span className="ed-num">{issue.line}:{issue.column ?? 1} </span>}
                  <IssueText issue={issue} className="ed-mg-issue__headline" />
                </li>
              ))}
            </ul>
          </Banner>
        )}
        {failure?.kind === 'invalid' && (
          <Banner tone="error" icon="error" title={t('dash.manage.banner.invalid_title')}>
            <p>{t('dash.manage.banner.invalid_body')}</p>
          </Banner>
        )}
      </div>

      <div className="ed-mg-edgrid">
        <div className="ed-mg-edmain">
          {viewing && (
            <div className="ed-mg-viewing" role="status">
              <MIcon name="preview" size={16} />
              <span>{t('dash.manage.revisions.viewing', { n: viewing.revision, by: viewing.by || '–' })}</span>
              <button type="button" className="lx-btn lx-btn--ghost lx-btn--sm ed-btn" onClick={() => setViewing(null)}>{t('dash.manage.revisions.back_to_mine')}</button>
              {!locked && viewing.revision !== base.revision && (
                <BusyButton className="lx-btn lx-btn--secondary lx-btn--sm ed-btn" icon="restore" busy={restoring} onClick={() => void restore(viewing.revision)}>
                  {t('dash.manage.revisions.restore')}
                </BusyButton>
              )}
            </div>
          )}
          {onRejected && !viewing && (
            <div className="ed-mg-viewing ed-mg-viewing--rejected" role="status">
              <MIcon name="warning_shape" size={16} />
              <span><strong>{t('dash.manage.rejected.marker')}.</strong> {t('dash.manage.rejected.marker_note')}</span>
            </div>
          )}
          <div className={`ed-mg-panes${showCompare ? ' ed-mg-panes--two' : ''}`}>
            <div className="ed-mg-pane">
              {showCompare && <h2 className="ed-mg-pane__h">{t('dash.manage.conflict.mine')}</h2>}
              {viewing ? (
                <YamlEditor value={viewing.text} readOnly label={t('dash.manage.editor.label_revision', { n: viewing.revision })} />
              ) : (
                <YamlEditor
                  ref={editor}
                  value={text}
                  onChange={(next) => {
                    setText(next)
                    if (savedWarnings.length) setSavedWarnings([])
                  }}
                  readOnly={locked || saving}
                  label={onRejected ? t('dash.manage.editor.label_rejected', { path }) : t('dash.manage.editor.label', { path })}
                  issues={shownIssues}
                  bands={diff?.a ? [diff.a] : []}
                  revealLine={diff?.a?.from ?? null}
                  onSave={() => {
                    // Ctrl+S follows the same rule as the button: nothing to save, or a blocked save, sends nothing.
                    if (canSave) void saveRef.current()
                  }}
                  describedBy="ed-mg-keys"
                />
              )}
            </div>
            {showCompare && conflict?.server && (
              <div className="ed-mg-pane">
                <h2 className="ed-mg-pane__h">{t('dash.manage.conflict.theirs', { n: conflict.server.revision })}</h2>
                <YamlEditor value={conflict.server.content} readOnly label={t('dash.manage.conflict.theirs_label', { n: conflict.server.revision })} bands={diff?.b ? [diff.b] : []} revealLine={diff?.b?.from ?? null} />
              </div>
            )}
          </div>
          <div className="ed-mg-bar">
            <p className="ed-mg-keys" id="ed-mg-keys">
              <span>{t('dash.manage.editor.hint_indent', { indent: 'Strg+]', outdent: 'Strg+[' })}</span>
              <span>{t('dash.manage.editor.hint_save', { key: 'Strg+S' })}</span>
              <span>{t('dash.manage.editor.hint_tab')}</span>
            </p>
            <p className={`ed-mg-size ed-num${tooBig ? ' ed-mg-size--bad' : ''}`} title={t('dash.manage.editor.size_title', { max: formatBytes(MAX_BYTES, i18n.language) })}>
              {formatBytes(size, i18n.language)} / {formatBytes(MAX_BYTES, i18n.language)}
            </p>
          </div>
          <div className="ed-mg-actions">
            {onDeleted && !isDraft && !locked && (
              <BusyButton className="lx-btn lx-btn--ghost ed-btn ed-mg-danger" icon="delete" busy={deleting} disabled={saving || restoring} onClick={() => void remove()}>
                {t('dash.manage.delete.button')}
              </BusyButton>
            )}
            <span className="ed-mg-actions__grow" />
            {!isDraft && kind === 'dashboard' && meta.dashboardId && !dirty && (
              <SearchLink search={`?dashboard=${encodeURIComponent(meta.dashboardId)}`} className="lx-btn lx-btn--secondary ed-btn">
                <MIcon name="open" size={16} />
                {t('dash.manage.editor.open_dashboard')}
              </SearchLink>
            )}
            {!locked && (
              <div className="ed-mg-savewrap">
                <BusyButton className="lx-btn lx-btn--primary ed-btn" icon="save" busy={saving} disabled={!canSave} onClick={() => void saveRef.current()} aria-describedby={whySaveBlocked ? 'ed-mg-why' : undefined}>
                  {saveLabel}
                </BusyButton>
                {whySaveBlocked && <p className="ed-mg-why" id="ed-mg-why">{whySaveBlocked}</p>}
              </div>
            )}
          </div>
        </div>

        <aside className="ed-mg-edside">
          {aside}
          <IssuesPanel
            phase={phase}
            issues={shownIssues}
            current={currentCheck || (refused?.forText === text)}
            hasResult={check !== null || refused !== null}
            summary={check?.summary}
            kind={kind}
            onJump={jump}
            onRetry={retrySession}
            refused={refused?.forText === text}
          />
          {!isDraft && (
            <RevisionsPanel
              hasHistory={meta.hasHistory}
              sourceType={sourceInfo?.type ?? null}
              items={revisions.data}
              loading={revisions.loading}
              failed={revisions.error !== null}
              currentRevision={base.revision}
              viewing={viewing?.revision ?? null}
              loadingView={loadingView}
              restoring={restoring}
              canRestore={!locked}
              onView={(n) => void view(n)}
              onRestore={(n) => void restore(n)}
              onRetry={revisions.reload}
            />
          )}
        </aside>
      </div>
    </div>
  )
}

function Banner({ tone, icon, title, children }: { tone: 'info' | 'warn' | 'error'; icon: string; title: string; children?: React.ReactNode }) {
  return (
    <div className={`ed-mg-banner ed-mg-banner--${tone}`} role={tone === 'error' ? 'alert' : 'status'}>
      <MIcon name={icon} size={18} />
      <div className="ed-mg-banner__body">
        <strong>{title}</strong>
        {children}
      </div>
    </div>
  )
}

function ConflictBanner({ conflict, onLoad, onKeep, onRetry, onCopy }: { conflict: Conflict; onLoad: () => void; onKeep: () => void; onRetry: () => void; onCopy: () => void }) {
  const { t } = useTranslation('extended_dashboards')
  if (conflict.loading) {
    return (
      <Banner tone="warn" icon="warning" title={t('dash.manage.conflict.title')}>
        {conflict.current && <p>{t('dash.manage.conflict.known', { n: conflict.current.revision })}</p>}
        <p>{t('dash.manage.conflict.loading')}</p>
      </Banner>
    )
  }
  if (conflict.gone) {
    return (
      <Banner tone="warn" icon="warning" title={t('dash.manage.conflict.gone_title')}>
        <p>{t('dash.manage.conflict.gone_body')}</p>
      </Banner>
    )
  }
  const server = conflict.server
  if (!server) {
    return (
      <Banner tone="warn" icon="warning" title={t('dash.manage.conflict.title')}>
        {conflict.current && <p>{t('dash.manage.conflict.known', { n: conflict.current.revision })}</p>}
        <p>{t('dash.manage.conflict.unreadable')}</p>
        <div className="ed-mg-banner__actions">
          <button type="button" className="lx-btn lx-btn--secondary ed-btn" onClick={onRetry}>{t('dash.manage.conflict.retry')}</button>
          <button type="button" className="lx-btn lx-btn--ghost ed-btn" onClick={onCopy}>{t('dash.manage.copy.button')}</button>
        </div>
      </Banner>
    )
  }
  return (
    <Banner tone="warn" icon="warning" title={t('dash.manage.conflict.title')}>
      <p>
        {t('dash.manage.conflict.body', { n: server.revision, by: server.updated_by || '–' })} <Time at={server.updated_at} />. {t('dash.manage.conflict.safe')}
      </p>
      {conflict.compare ? (
        <p>{t('dash.manage.conflict.comparing')}</p>
      ) : null}
      <div className="ed-mg-banner__actions">
        <button type="button" className="lx-btn lx-btn--secondary ed-btn" onClick={onLoad}>{t('dash.manage.conflict.load')}</button>
        {!conflict.compare && <button type="button" className="lx-btn lx-btn--secondary ed-btn" onClick={onKeep}>{t('dash.manage.conflict.keep')}</button>}
      </div>
    </Banner>
  )
}

function FailureBanner({ failure, onRetry, onDismiss }: { failure: Exclude<SaveFailure, { kind: 'invalid' | 'unauthorized' }>; onRetry: () => void; onDismiss: () => void }) {
  const { t } = useTranslation('extended_dashboards')
  const retry = <button type="button" className="lx-btn lx-btn--secondary ed-btn" onClick={onRetry}>{t('dash.manage.save.retry')}</button>
  switch (failure.kind) {
    case 'network':
      return <Banner tone="error" icon="wifi_off" title={t('dash.manage.failure.network_title')}><p>{t('dash.manage.failure.network')}</p><div className="ed-mg-banner__actions">{retry}</div></Banner>
    case 'starting':
      return <Banner tone="error" icon="error" title={t('dash.manage.failure.starting_title')}><p>{t('dash.manage.failure.starting')}</p><div className="ed-mg-banner__actions">{retry}</div></Banner>
    case 'busy':
      return <Banner tone="error" icon="warning" title={t('dash.manage.failure.busy_title')}><p>{t('dash.manage.failure.busy')}</p><div className="ed-mg-banner__actions">{retry}</div></Banner>
    case 'readonly':
      return <Banner tone="error" icon="lock" title={t('dash.manage.failure.readonly_title')}><p>{t('dash.manage.failure.readonly')}</p><p><ViewLink view={{ page: 'tab', tab: 'sources' }} className="ed-mg-link">{t('dash.manage.banner.readonly_next')}</ViewLink></p></Banner>
    case 'forbidden':
      return <Banner tone="error" icon="lock" title={t('dash.manage.failure.forbidden_title')}><p>{t('dash.manage.failure.forbidden')}</p></Banner>
    case 'gone':
      return <Banner tone="error" icon="error" title={t('dash.manage.failure.gone_title')}><p>{t('dash.manage.failure.gone')}</p></Banner>
    case 'write':
      return (
        <Banner tone="error" icon="error" title={t('dash.manage.failure.write_title')}>
          <p>{t('dash.manage.failure.write')}</p>
          {failure.message && <p className="ed-mg-quiet ed-mg-reason">{failure.message}</p>}
          {failure.detail && <pre className="ed-mg-raw">{failure.detail}</pre>}
          <div className="ed-mg-banner__actions">{retry}<button type="button" className="lx-btn lx-btn--ghost ed-btn" onClick={onDismiss}>{t('dash.common.close')}</button></div>
        </Banner>
      )
    default:
      return (
        <Banner tone="error" icon="error" title={t('dash.manage.failure.other_title')}>
          <p>{t('dash.manage.failure.other')}</p>
          {failure.message && <p className="ed-mg-quiet ed-mg-reason">{failure.message}{failure.code ? ` (${failure.code})` : ''}</p>}
          <div className="ed-mg-banner__actions">{retry}</div>
        </Banner>
      )
  }
}
