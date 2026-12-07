// New document: choose source, kind, file name and a starting text, then the
// normal editor opens on it. Nothing is stored until "Save" there.
import React from 'react'
import { useTranslation } from 'react-i18next'
import { dashApi } from '../api'
import { manageSearch, navigateSearch } from '../location'
import type { DocListItem, SourceItem } from '../types'
import { DocumentEditor } from './DocumentEditor'
import { useRemote } from './hooks'
import { MIcon } from './icons'
import { ACCESS_FILE, checkDocumentName, suggestName } from './names'
import type { NameProblem } from './names'
import { buildTemplate, idFromFileName } from './templates'
import type { TemplateId } from './templates'
import { Field, LoadError, ViewLink, Skeleton } from './ui'

interface Loaded { sources: SourceItem[]; documents: DocListItem[] }

async function loadBoth(signal: AbortSignal): Promise<Loaded> {
  const [sources, documents] = await Promise.all([dashApi.sources(signal), dashApi.documents({}, signal)])
  return { sources: sources.sources, documents: documents.documents }
}

const isWritable = (s: SourceItem): boolean => s.type === 'db' || s.writable !== false

export function NewDocument() {
  const { t } = useTranslation('extended_dashboards')
  const remote = useRemote(loadBoth, 'new')
  const [source, setSource] = React.useState('local')
  const [kind, setKind] = React.useState<'dashboard' | 'access'>('dashboard')
  const [title, setTitle] = React.useState('')
  const [fileName, setFileName] = React.useState('')
  const [nameTouched, setNameTouched] = React.useState(false)
  const [template, setTemplate] = React.useState<'blank' | 'rooms'>('blank')
  const [started, setStarted] = React.useState<{ text: string; name: string; source: string; kind: 'dashboard' | 'access' } | null>(null)
  const [tried, setTried] = React.useState(false)

  const back = (
    <ViewLink view={{ page: 'tab', tab: 'documents' }} className="ed-back">
      <MIcon name="arrow_back" size={18} />
      <span>{t('dash.manage.editor.back')}</span>
    </ViewLink>
  )

  const data = remote.data
  const writable = React.useMemo(() => (data ? data.sources.filter(isWritable) : []), [data])
  const hidden = data ? data.sources.length - writable.length : 0
  const taken = React.useMemo(() => (data ? data.documents.filter((d) => d.source === source).map((d) => d.path) : []), [data, source])
  const hasAccess = taken.includes(ACCESS_FILE)

  // When the chosen kind is not possible in the chosen source, fall back.
  React.useEffect(() => {
    if (kind === 'access' && hasAccess) setKind('dashboard')
  }, [kind, hasAccess])
  React.useEffect(() => {
    if (data && !writable.some((s) => s.name === source) && writable[0]) setSource(writable[0].name)
  }, [data, writable, source])

  if (started) {
    const doneSearch = manageSearch({ page: 'editor', source: started.source, path: started.name })
    return (
      <DocumentEditor
        source={started.source}
        path={started.name}
        kind={started.kind}
        draft={started.text}
        save={(text, rev) => dashApi.saveDocument(started.source, started.name, text, rev)}
        onCreated={() => navigateSearch(doneSearch, 'replace', true)}
        back={back}
      />
    )
  }
  if (!data) {
    if (remote.error) return <LoadError error={remote.error} starting={remote.starting} onRetry={remote.reload} back={back} />
    return (
      <Skeleton starting={remote.starting}>
        <div className="ed-skel__bar" />
        <div className="ed-skel__card ed-mg-skel__form" />
      </Skeleton>
    )
  }

  const effectiveName = kind === 'access' ? ACCESS_FILE : fileName.trim()
  const problem = checkDocumentName(effectiveName, kind, taken)
  const nameError = tried || (nameTouched && effectiveName) ? nameProblemText(t, problem) : null
  const onTitle = (value: string) => {
    setTitle(value)
    if (!nameTouched) setFileName(suggestName(value))
  }
  const start = (event: React.FormEvent) => {
    event.preventDefault()
    setTried(true)
    if (problem) return
    const id = idFromFileName(effectiveName)
    const chosen: TemplateId = kind === 'access' ? 'access' : template
    const text = buildTemplate(chosen, { id, title: title.trim() || t('dash.manage.new.default_title'), comment: t('dash.manage.new.template_comment') })
    setStarted({ text, name: effectiveName, source, kind })
  }

  return (
    <div className="ed-mg-newpage">
      <header className="ed-mg-edhead">
        <div className="ed-mg-edhead__top">
          {back}
          <h1 className="ed-mg-edhead__title">{t('dash.manage.new.title')}</h1>
        </div>
        <p className="ed-mg-quiet">{t('dash.manage.new.lead')}</p>
      </header>
      <form className="lx-card ed-mg-form" onSubmit={start} noValidate>
        <Field id="ed-mg-n-source" label={t('dash.manage.new.source')} hint={hidden > 0 ? t('dash.manage.new.hidden_sources', { count: hidden }) : undefined}>
          <select id="ed-mg-n-source" className="lx-select" value={source} onChange={(e) => setSource(e.target.value)} aria-describedby={hidden > 0 ? 'ed-mg-n-source-hint' : undefined}>
            {writable.map((s) => <option key={s.name} value={s.name}>{s.name} ({t(`dash.manage.source.type_${s.type}`)})</option>)}
          </select>
        </Field>

        <fieldset className="ed-mg-fieldset">
          <legend className="lx-label">{t('dash.manage.new.kind')}</legend>
          <div className="ed-mg-choices">
            <label className={`ed-mg-choice${kind === 'dashboard' ? ' ed-mg-choice--on' : ''}`}>
              <input type="radio" name="kind" checked={kind === 'dashboard'} onChange={() => setKind('dashboard')} />
              <span><strong>{t('dash.manage.kind.dashboard')}</strong><span className="ed-mg-quiet">{t('dash.manage.new.kind_dashboard')}</span></span>
            </label>
            <label className={`ed-mg-choice${kind === 'access' ? ' ed-mg-choice--on' : ''}${hasAccess ? ' ed-mg-choice--off' : ''}`}>
              <input type="radio" name="kind" checked={kind === 'access'} disabled={hasAccess} onChange={() => setKind('access')} />
              <span>
                <strong>{t('dash.manage.kind.access')} (<code>access.yaml</code>)</strong>
                <span className="ed-mg-quiet">{hasAccess ? t('dash.manage.new.kind_access_exists', { source }) : t('dash.manage.new.kind_access')}</span>
              </span>
            </label>
          </div>
        </fieldset>

        {kind === 'dashboard' && (
          <Field id="ed-mg-n-title" label={t('dash.manage.new.dash_title')} optional hint={t('dash.manage.new.dash_title_hint')}>
            <input id="ed-mg-n-title" className="lx-input" value={title} maxLength={100} onChange={(e) => onTitle(e.target.value)} aria-describedby="ed-mg-n-title-hint" />
          </Field>
        )}

        <Field id="ed-mg-n-name" label={t('dash.manage.new.file')} error={nameError} hint={t('dash.manage.new.file_hint')}>
          <input
            id="ed-mg-n-name"
            className="lx-input ed-mono"
            value={effectiveName}
            readOnly={kind === 'access'}
            spellCheck={false}
            autoCapitalize="off"
            placeholder="mein-dashboard.yaml"
            aria-invalid={nameError ? true : undefined}
            aria-describedby={`ed-mg-n-name-hint${nameError ? ' ed-mg-n-name-err' : ''}`}
            onChange={(e) => {
              setNameTouched(true)
              setFileName(e.target.value)
            }}
          />
        </Field>

        <fieldset className="ed-mg-fieldset">
          <legend className="lx-label">{t('dash.manage.new.template')}</legend>
          {kind === 'access' ? (
            <p className="ed-mg-quiet">{t('dash.manage.new.template_access')}</p>
          ) : (
            <div className="ed-mg-choices">
              {(['blank', 'rooms'] as const).map((id) => (
                <label key={id} className={`ed-mg-choice${template === id ? ' ed-mg-choice--on' : ''}`}>
                  <input type="radio" name="template" checked={template === id} onChange={() => setTemplate(id)} />
                  <span><strong>{t(`dash.manage.new.template_${id}`)}</strong><span className="ed-mg-quiet">{t(`dash.manage.new.template_${id}_body`)}</span></span>
                </label>
              ))}
            </div>
          )}
        </fieldset>

        <div className="ed-mg-actions">
          <ViewLink view={{ page: 'tab', tab: 'documents' }} className="lx-btn lx-btn--ghost ed-btn">{t('dash.manage.confirm.cancel')}</ViewLink>
          <span className="ed-mg-actions__grow" />
          <button type="submit" className="lx-btn lx-btn--primary ed-btn">{t('dash.manage.new.continue')}</button>
        </div>
        <p className="ed-mg-quiet">{t('dash.manage.new.not_stored')}</p>
      </form>
    </div>
  )
}

function nameProblemText(t: (key: string, opts?: Record<string, unknown>) => string, problem: NameProblem | null): string | null {
  if (!problem) return null
  return t(`dash.manage.new.name_${problem}`)
}
