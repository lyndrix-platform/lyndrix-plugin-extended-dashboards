// The form to add or change a git or folder source, in the runtime's sheet.
import React from 'react'
import { useTranslation } from 'react-i18next'
import { dashApi } from '../api'
import { Section, Sheet } from '../ui/Sheet'
import type { AuthType, SourceConfig, SourceInput, SourceItem } from '../types'
import { closeSheet, showToast } from '../uiState'
import { toApiError } from './hooks'
import { DEFAULT_INTERVAL, MAX_INTERVAL, MIN_INTERVAL, checkGitUrl, checkInterval, isSourceName } from './names'
import { BusyButton, Field } from './ui'

type FieldKey = 'name' | 'url' | 'branch' | 'subdir' | 'interval' | 'auth' | 'secret' | 'path'

/** Which field does a server message talk about? The API names it at the start of the message. */
export function fieldOfServerError(code: string, message: string): FieldKey | null {
  if (code === 'invalid_secret' || code === 'no_credential') return 'secret'
  const m = message.toLowerCase()
  if (m.startsWith('source name') || (code === 'conflict' && (m.includes('already exists') || m.includes('reserved')))) return 'name'
  if (m.startsWith('git url')) return 'url'
  if (m.startsWith('branch')) return 'branch'
  if (m.startsWith('subdir')) return 'subdir'
  if (m.startsWith('interval')) return 'interval'
  if (m.startsWith('auth_type')) return 'auth'
  if (m.startsWith('path') || m.startsWith('directory')) return 'path'
  return null
}

export interface SourceSheetProps {
  /** present: edit this source; absent: add one */
  source?: SourceItem
  onDone: () => void
}

export function SourceSheet({ source, onDone }: SourceSheetProps) {
  const { t } = useTranslation('extended_dashboards')
  const editing = !!source
  const cfg: SourceConfig = source?.config ?? {}
  const [name, setName] = React.useState(source?.name ?? '')
  const [type, setType] = React.useState<'git' | 'path'>(source?.type === 'path' ? 'path' : 'git')
  const [url, setUrl] = React.useState(cfg.url ?? '')
  const [branch, setBranch] = React.useState(cfg.branch ?? 'main')
  const [subdir, setSubdir] = React.useState(cfg.subdir ?? '')
  const [interval, setInterval] = React.useState(String(cfg.interval_minutes ?? DEFAULT_INTERVAL))
  const [auth, setAuth] = React.useState<AuthType>(cfg.auth_type ?? 'none')
  const [secret, setSecret] = React.useState('')
  const [dropSecret, setDropSecret] = React.useState(false)
  const [mapping, setMapping] = React.useState(cfg.allow_group_mapping === true)
  const [path, setPath] = React.useState(cfg.path ?? '')
  const [errors, setErrors] = React.useState<Partial<Record<FieldKey, string>>>({})
  const [formError, setFormError] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState(false)

  const storedAuth = cfg.auth_type ?? 'none'
  const hasStored = source?.has_secret === true

  const validate = (): Partial<Record<FieldKey, string>> => {
    const found: Partial<Record<FieldKey, string>> = {}
    if (!editing && !isSourceName(name)) found.name = t('dash.manage.source.err_name')
    if (type === 'path') {
      if (!path.trim()) found.path = t('dash.manage.source.err_path_required')
      else if (!path.startsWith('/')) found.path = t('dash.manage.source.err_path_absolute')
      else if (path.split('/').includes('..')) found.path = t('dash.manage.source.err_path_dots')
      return found
    }
    const urlProblem = checkGitUrl(url)
    if (urlProblem) found.url = t(`dash.manage.source.err_url_${urlProblem}`)
    if (!branch.trim()) found.branch = t('dash.manage.source.err_branch')
    if (checkInterval(interval) === null) found.interval = t('dash.manage.source.err_interval', { min: MIN_INTERVAL, max: MAX_INTERVAL })
    if (!urlProblem) {
      if (auth === 'token' && !url.startsWith('https://')) found.auth = t('dash.manage.source.err_auth_token')
      if (auth === 'ssh' && !(url.startsWith('ssh://') || /^[^@\s]+@[^:\s]+:\S+$/.test(url))) found.auth = t('dash.manage.source.err_auth_ssh')
    }
    const needsNew = auth !== 'none' && !dropSecret && (!editing || !hasStored || auth !== storedAuth)
    if (needsNew && !secret.trim()) found.secret = t(auth === 'ssh' ? 'dash.manage.source.err_secret_ssh' : 'dash.manage.source.err_secret_token')
    return found
  }

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    const found = validate()
    setErrors(found)
    setFormError(null)
    if (Object.keys(found).length) {
      document.getElementById(`ed-mg-s-${Object.keys(found)[0]}`)?.focus()
      return
    }
    const config: SourceConfig =
      type === 'path'
        ? { path: path.trim(), allow_group_mapping: mapping }
        : { url: url.trim(), branch: branch.trim(), subdir: subdir.trim(), interval_minutes: Number(interval), auth_type: auth, allow_group_mapping: mapping }
    const body: SourceInput = editing ? { config } : { name, type, config }
    if (type === 'git' && auth !== 'none') {
      if (secret.trim()) body.secret = secret
      else if (dropSecret) body.secret = null
    } else if (editing && type === 'git' && dropSecret) body.secret = null
    setBusy(true)
    try {
      if (source) await dashApi.updateSource(source.name, body)
      else await dashApi.createSource(body)
      showToast({ tone: 'ok', text: t(editing ? 'dash.manage.source.saved' : 'dash.manage.source.added', { name: source?.name ?? name }) })
      closeSheet()
      onDone()
    } catch (err) {
      const e = toApiError(err)
      const field = fieldOfServerError(e.code, e.message)
      if (field) {
        setErrors({ [field]: e.message })
        document.getElementById(`ed-mg-s-${field}`)?.focus()
      } else {
        setFormError(e.status === 0 ? t('dash.errors.network') : `${e.message}`)
      }
    } finally {
      setBusy(false)
    }
  }

  const err = (key: FieldKey) => errors[key] ?? null
  const described = (key: FieldKey, hint: boolean) => `${hint ? `ed-mg-s-${key}-hint ` : ''}${err(key) ? `ed-mg-s-${key}-err` : ''}`.trim() || undefined

  return (
    <Sheet title={t(editing ? 'dash.manage.source.edit_title' : 'dash.manage.source.add_title')} icon={type === 'git' ? 'git' : 'folder'} size="mid">
      <form className="ed-mg-sheetform" onSubmit={(e) => void submit(e)} noValidate>
        {formError && (
          <div className="ed-mg-banner ed-mg-banner--error" role="alert">
            <div className="ed-mg-banner__body"><strong>{t('dash.manage.source.form_error')}</strong><p>{formError}</p></div>
          </div>
        )}
        {!editing && (
          <>
            <Field id="ed-mg-s-name" label={t('dash.manage.source.name')} error={err('name')} hint={t('dash.manage.source.name_hint')}>
              <input id="ed-mg-s-name" className="lx-input ed-mono" value={name} maxLength={48} spellCheck={false} autoCapitalize="off" data-autofocus aria-invalid={err('name') ? true : undefined} aria-describedby={described('name', true)} onChange={(e) => setName(e.target.value)} />
            </Field>
            <fieldset className="ed-mg-fieldset">
              <legend className="lx-label">{t('dash.manage.source.type')}</legend>
              <div className="ed-mg-choices">
                {(['git', 'path'] as const).map((value) => (
                  <label key={value} className={`ed-mg-choice${type === value ? ' ed-mg-choice--on' : ''}`}>
                    <input type="radio" name="source-type" checked={type === value} onChange={() => setType(value)} />
                    <span><strong>{t(`dash.manage.source.type_${value}`)}</strong><span className="ed-mg-quiet">{t(`dash.manage.source.explain_${value}`)}</span></span>
                  </label>
                ))}
              </div>
            </fieldset>
          </>
        )}
        {editing && <p className="ed-mg-quiet">{t('dash.manage.source.editing', { name: source.name, type: t(`dash.manage.source.type_${source.type}`) })}</p>}

        {type === 'git' ? (
          <>
            <Field id="ed-mg-s-url" label={t('dash.manage.source.url')} error={err('url')} hint={t('dash.manage.source.url_hint')}>
              <input id="ed-mg-s-url" className="lx-input ed-mono" value={url} placeholder="https://git.example/team/dashboards.git" spellCheck={false} autoCapitalize="off" aria-invalid={err('url') ? true : undefined} aria-describedby={described('url', true)} data-autofocus={editing ? true : undefined} onChange={(e) => setUrl(e.target.value)} />
            </Field>
            <div className="ed-mg-grid2">
              <Field id="ed-mg-s-branch" label={t('dash.manage.source.branch')} error={err('branch')}>
                <input id="ed-mg-s-branch" className="lx-input ed-mono" value={branch} spellCheck={false} autoCapitalize="off" aria-invalid={err('branch') ? true : undefined} aria-describedby={described('branch', false)} onChange={(e) => setBranch(e.target.value)} />
              </Field>
              <Field id="ed-mg-s-interval" label={t('dash.manage.source.interval')} error={err('interval')} hint={t('dash.manage.source.interval_hint', { min: MIN_INTERVAL, max: MAX_INTERVAL })}>
                <input id="ed-mg-s-interval" className="lx-input ed-num" inputMode="numeric" value={interval} aria-invalid={err('interval') ? true : undefined} aria-describedby={described('interval', true)} onChange={(e) => setInterval(e.target.value)} />
              </Field>
            </div>
            <Field id="ed-mg-s-subdir" label={t('dash.manage.source.subdir')} optional error={err('subdir')} hint={t('dash.manage.source.subdir_hint')}>
              <input id="ed-mg-s-subdir" className="lx-input ed-mono" value={subdir} placeholder="dashboards" spellCheck={false} autoCapitalize="off" aria-invalid={err('subdir') ? true : undefined} aria-describedby={described('subdir', true)} onChange={(e) => setSubdir(e.target.value)} />
            </Field>

            <Section title={t('dash.manage.source.access')} icon="key">
              <Field id="ed-mg-s-auth" label={t('dash.manage.source.auth')} error={err('auth')}>
                <select id="ed-mg-s-auth" className="lx-select" value={auth} aria-invalid={err('auth') ? true : undefined} aria-describedby={described('auth', false)} onChange={(e) => { setAuth(e.target.value as AuthType); setDropSecret(false) }}>
                  <option value="none">{t('dash.manage.source.auth_none')}</option>
                  <option value="token">{t('dash.manage.source.auth_token')}</option>
                  <option value="ssh">{t('dash.manage.source.auth_ssh')}</option>
                </select>
              </Field>
              {auth !== 'none' && (
                <Field
                  id="ed-mg-s-secret"
                  label={t(auth === 'ssh' ? 'dash.manage.source.secret_ssh' : 'dash.manage.source.secret_token')}
                  error={err('secret')}
                  hint={editing && hasStored ? t('dash.manage.source.secret_keep') : t('dash.manage.source.secret_vault')}
                >
                  {auth === 'ssh' ? (
                    <textarea id="ed-mg-s-secret" className="lx-textarea ed-mono ed-mg-secret" rows={6} value={secret} spellCheck={false} autoCapitalize="off" autoComplete="off" disabled={dropSecret} placeholder={t('dash.manage.source.secret_ssh_placeholder')} aria-invalid={err('secret') ? true : undefined} aria-describedby={described('secret', true)} onChange={(e) => setSecret(e.target.value)} />
                  ) : (
                    <input id="ed-mg-s-secret" className="lx-input ed-mono" type="password" value={secret} autoComplete="new-password" spellCheck={false} disabled={dropSecret} placeholder={editing && hasStored ? '••••••••' : ''} aria-invalid={err('secret') ? true : undefined} aria-describedby={described('secret', true)} onChange={(e) => setSecret(e.target.value)} />
                  )}
                </Field>
              )}
              {editing && hasStored && (
                <label className="ed-mg-check">
                  <input type="checkbox" checked={dropSecret} onChange={(e) => { setDropSecret(e.target.checked); if (e.target.checked) setSecret('') }} />
                  <span>{t('dash.manage.source.secret_drop')}</span>
                </label>
              )}
            </Section>
          </>
        ) : (
          <Field id="ed-mg-s-path" label={t('dash.manage.source.folder')} error={err('path')} hint={<>{t('dash.manage.source.folder_hint')} {t('dash.manage.source.folder_cluster')}</>}>
            <input id="ed-mg-s-path" className="lx-input ed-mono" value={path} placeholder="/data/dashboards" spellCheck={false} autoCapitalize="off" aria-invalid={err('path') ? true : undefined} aria-describedby={described('path', true)} data-autofocus={editing ? true : undefined} onChange={(e) => setPath(e.target.value)} />
          </Field>
        )}

        <label className="ed-mg-check ed-mg-check--block">
          <input type="checkbox" checked={mapping} onChange={(e) => setMapping(e.target.checked)} />
          <span>
            <strong>{t('dash.manage.source.mapping')}</strong>
            <span className="ed-mg-quiet">{t('dash.manage.source.mapping_risk')}</span>
          </span>
        </label>

        <div className="ed-mg-actions">
          <button type="button" className="lx-btn lx-btn--ghost ed-btn" onClick={closeSheet} disabled={busy}>{t('dash.manage.confirm.cancel')}</button>
          <span className="ed-mg-actions__grow" />
          <BusyButton type="submit" className="lx-btn lx-btn--primary ed-btn" busy={busy}>{t(editing ? 'dash.manage.source.save' : 'dash.manage.source.add')}</BusyButton>
        </div>
      </form>
    </Sheet>
  )
}
