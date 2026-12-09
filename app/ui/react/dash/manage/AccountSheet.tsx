// The form to add or change one shared account of a connector, in the runtime's
// sheet. The fields come from the connector's `account_schema`; the request goes
// to the connector plugin's own routes (`accounts_api.base`).
//
// Secrets: a secret field is a password input that is never prefilled. Its value
// lives in this component's state only while the sheet is open — it is sent in
// the request body, never put into a store, a toast, the address or a log, and
// dropped from the state once the account is saved.
import React from 'react'
import { useTranslation } from 'react-i18next'
import { dashApi } from '../api'
import { Sheet } from '../ui/Sheet'
import type { AccountField, AccountItem, AccountSchema, AccountsApi, ConnectorInfo } from '../types'
import { closeSheet, showToast } from '../uiState'
import { buildAccountBody, buildTestBody, checkForm, fieldOfAccountError, initialForm, MAX_GROUP_NAME, MAX_GROUPS, MAX_LABEL, testOutcome, withoutKey, withoutSecrets } from './accountForm'
import type { FormErrors, FormState } from './accountForm'
import { toApiError } from './hooks'
import { MIcon } from './icons'
import { BusyButton, Field } from './ui'

export type TestResult = { ok: true } | { ok: false; code: string }

/** A text of the connector's own locale namespace, or its plain fallback. */
export function useConnectorText(namespace: string | null | undefined) {
  const { i18n } = useTranslation('extended_dashboards')
  return React.useCallback(
    (key: string | undefined, fallback: string | undefined): string => {
      if (namespace && key && i18n.exists(key, { ns: namespace })) return i18n.t(key, { ns: namespace })
      return fallback ?? ''
    },
    [i18n, namespace],
  )
}

/** The outcome of "check the connection", as one line with its next step. */
export function TestLine({ result }: { result: TestResult }) {
  const { t } = useTranslation('extended_dashboards')
  if (result.ok) {
    return (
      <div className="ed-mg-result ed-mg-result--ok" role="status">
        <MIcon name="check_circle" size={18} />
        <div className="ed-mg-result__body"><strong>{t('dash.manage.accounts.test_ok')}</strong></div>
      </div>
    )
  }
  const outcome = testOutcome(result.code)
  return (
    <div className="ed-mg-result ed-mg-result--bad" role="alert">
      <MIcon name="warning_shape" size={18} />
      <div className="ed-mg-result__body">
        <strong>{t('dash.manage.accounts.test_failed')}</strong>
        <p>{t(`dash.manage.accounts.test_err.${outcome}`, { code: result.code })}</p>
      </div>
    </div>
  )
}

export interface AccountSheetProps {
  connector: ConnectorInfo
  schema: AccountSchema
  api: AccountsApi
  /** present: change this account; absent: add one */
  account?: AccountItem
  /** ids that already exist at this connector */
  taken: readonly string[]
  onDone: () => void
}

export function AccountSheet({ connector, schema, api, account, taken, onDone }: AccountSheetProps) {
  const { t } = useTranslation('extended_dashboards')
  const text = useConnectorText(connector.i18n_namespace)
  const editing = !!account
  const [form, setForm] = React.useState<FormState>(() => {
    const start = initialForm(schema, account)
    // The first account of a connector is the one everybody should get.
    return editing || taken.length > 0 ? start : { ...start, default: true }
  })
  const [errors, setErrors] = React.useState<FormErrors>({})
  const [serverErrors, setServerErrors] = React.useState<Record<string, string>>({})
  const [formError, setFormError] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState<'save' | 'test' | null>(null)
  const [tested, setTested] = React.useState<TestResult | null>(null)
  const name = connector.name ?? connector.connector

  /** A field the user touches is no longer marked: the reported problem was about the old value. */
  const clearProblem = (key: string) => {
    setErrors((e) => (key in e ? withoutKey(e, key) : e))
    setServerErrors((e) => (key in e ? withoutKey(e, key) : e))
  }
  const setValue = (key: string, value: string | boolean) => {
    setForm((f) => ({ ...f, values: { ...f.values, [key]: value } }))
    setTested(null)
    clearProblem(key)
  }
  const setOwn = (key: 'id' | 'label' | 'groups', value: string) => {
    setForm((f) => ({ ...f, [key]: value }))
    clearProblem(key)
  }
  const problemText = (key: string): string | null => {
    if (serverErrors[key]) return serverErrors[key]
    const problem = errors[key]
    if (!problem) return null
    if (key === 'id') return t(`dash.manage.accounts.err_id_${problem}`)
    if (problem === 'label_long') return t('dash.manage.accounts.err_label_long', { max: MAX_LABEL })
    if (problem === 'groups_many') return t('dash.manage.accounts.err_groups_many', { max: MAX_GROUPS })
    if (problem === 'group_long') return t('dash.manage.accounts.err_group_long', { max: MAX_GROUP_NAME })
    return t('dash.manage.accounts.err_required')
  }
  const inputId = (key: string) => `ed-mg-a-${key}`
  const focusFirst = (keys: string[]) => document.getElementById(inputId(keys[0]))?.focus()

  /** Show a refusal of the connector at its field, or above the form. */
  const showFailure = (err: unknown) => {
    const e = toApiError(err)
    const field = fieldOfAccountError(e, schema)
    if (e.status === 403) setFormError(t('dash.manage.accounts.forbidden', { permission: api.permission }))
    else if (e.status === 0) setFormError(t('dash.errors.network'))
    else if (e.code === 'secret_store_failed') setFormError(t('dash.manage.accounts.err_secret_store'))
    else if (field) {
      // The connector's own words are English; lead with ours and keep its reason.
      setServerErrors({ [field]: e.code === 'required' ? t('dash.manage.accounts.err_required') : t('dash.manage.accounts.err_refused', { message: e.message }) })
      focusFirst([field])
    } else setFormError(e.message)
  }

  const validate = (): boolean => {
    const found = checkForm(schema, form, account, taken)
    setErrors(found)
    setServerErrors({})
    setFormError(null)
    const keys = Object.keys(found)
    if (keys.length) focusFirst(keys)
    return keys.length === 0
  }

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (busy || !validate()) return
    const id = account?.id ?? form.id
    setBusy('save')
    try {
      await dashApi.plugin(api.base, `/accounts/${encodeURIComponent(id)}`, { method: 'PUT', body: buildAccountBody(schema, form, account) })
      setForm((f) => withoutSecrets(schema, f))
      showToast({ tone: 'ok', text: t(editing ? 'dash.manage.accounts.saved' : 'dash.manage.accounts.added', { label: form.label.trim(), connector: name }) })
      closeSheet()
      onDone()
    } catch (err) {
      showFailure(err)
    } finally {
      setBusy(null)
    }
  }

  const test = async () => {
    if (busy) return
    // The test needs the connection fields only; the label and the id may still be empty.
    const found = checkForm(schema, form, account, taken)
    const relevant = Object.fromEntries(Object.entries(found).filter(([key]) => schema.fields.some((f) => f.key === key)))
    setErrors(relevant)
    setServerErrors({})
    setFormError(null)
    if (Object.keys(relevant).length) {
      focusFirst(Object.keys(relevant))
      return
    }
    setBusy('test')
    setTested(null)
    try {
      const answer = await dashApi.plugin<{ ok?: boolean; error?: string }>(api.base, '/accounts/test', { method: 'POST', body: buildTestBody(schema, form, account), slow: true })
      setTested(answer.ok === true ? { ok: true } : { ok: false, code: typeof answer.error === 'string' ? answer.error : 'error' })
    } catch (err) {
      showFailure(err)
    } finally {
      setBusy(null)
    }
  }

  const control = (field: AccountField) => {
    const id = inputId(field.key)
    const label = text(field.label_key, field.label) || field.key
    const help = text(field.help_key, field.help)
    const error = problemText(field.key)
    const described = `${help ? `${id}-hint ` : ''}${error ? `${id}-err` : ''}`.trim() || undefined
    const value = form.values[field.key]
    if (field.type === 'bool') {
      return (
        <label key={field.key} className="ed-mg-check ed-mg-check--block">
          <input id={id} type="checkbox" checked={value === true} onChange={(e) => setValue(field.key, e.target.checked)} />
          <span>
            <strong>{label}</strong>
            {help && <span className="ed-mg-quiet">{help}</span>}
          </span>
        </label>
      )
    }
    const stored = field.type === 'secret' && account?.has?.[field.key] === true
    // A connector usually says itself where the secret is kept; the page adds its own sentence only where that is
    // missing, and always the note that a stored value stays when the field is left empty.
    const secretHint = stored ? <>{help} {t('dash.manage.accounts.secret_keep')}</> : help || t('dash.manage.accounts.secret_new')
    const hint = field.type === 'secret' ? secretHint : help || undefined
    const common = {
      id,
      value: typeof value === 'string' ? value : '',
      'aria-invalid': error ? (true as const) : undefined,
      'aria-describedby': field.type === 'secret' ? `${id}-hint${error ? ` ${id}-err` : ''}` : described,
    }
    return (
      <Field key={field.key} id={id} label={label} optional={!field.required} error={error} hint={hint}>
        {field.type === 'select' ? (
          <select {...common} className="lx-select" onChange={(e) => setValue(field.key, e.target.value)}>
            {!field.required && <option value="" />}
            {(field.options ?? []).map((option) => <option key={option} value={option}>{option}</option>)}
          </select>
        ) : field.type === 'secret' ? (
          <input {...common} className="lx-input ed-mono" type="password" autoComplete="new-password" spellCheck={false} autoCapitalize="off" placeholder={stored ? '••••••••' : ''} onChange={(e) => setValue(field.key, e.target.value)} />
        ) : (
          <input {...common} className="lx-input ed-mono" type="text" inputMode={field.type === 'url' ? 'url' : undefined} autoComplete="off" spellCheck={false} autoCapitalize="off" onChange={(e) => setValue(field.key, e.target.value)} />
        )}
      </Field>
    )
  }

  const idError = problemText('id')
  const labelError = problemText('label')
  const groupsError = problemText('groups')
  return (
    <Sheet title={t(editing ? 'dash.manage.accounts.edit_title' : 'dash.manage.accounts.add_title', { connector: name })} icon="key" size="mid">
      <form className="ed-mg-sheetform" onSubmit={(e) => void submit(e)} noValidate autoComplete="off">
        {formError && (
          <div className="ed-mg-banner ed-mg-banner--error" role="alert">
            <div className="ed-mg-banner__body"><strong>{t('dash.manage.accounts.form_error')}</strong><p>{formError}</p></div>
          </div>
        )}
        {editing ? (
          <p className="ed-mg-quiet">{t('dash.manage.accounts.editing', { id: account.id })}</p>
        ) : (
          <Field id={inputId('id')} label={t('dash.manage.accounts.id')} error={idError} hint={t('dash.manage.accounts.id_hint')}>
            <input id={inputId('id')} className="lx-input ed-mono" value={form.id} maxLength={40} spellCheck={false} autoCapitalize="off" autoComplete="off" data-autofocus aria-invalid={idError ? true : undefined} aria-describedby={`${inputId('id')}-hint${idError ? ` ${inputId('id')}-err` : ''}`} onChange={(e) => setOwn('id', e.target.value)} />
          </Field>
        )}
        <Field id={inputId('label')} label={t('dash.manage.accounts.label')} error={labelError} hint={t('dash.manage.accounts.label_hint')}>
          <input id={inputId('label')} className="lx-input" value={form.label} maxLength={MAX_LABEL} autoComplete="off" data-autofocus={editing ? true : undefined} aria-invalid={labelError ? true : undefined} aria-describedby={`${inputId('label')}-hint${labelError ? ` ${inputId('label')}-err` : ''}`} onChange={(e) => setOwn('label', e.target.value)} />
        </Field>

        {schema.fields.map(control)}

        <Field id={inputId('groups')} label={t('dash.manage.accounts.groups')} optional error={groupsError} hint={t('dash.manage.accounts.groups_hint')}>
          <input id={inputId('groups')} className="lx-input" value={form.groups} autoComplete="off" spellCheck={false} aria-invalid={groupsError ? true : undefined} aria-describedby={`${inputId('groups')}-hint${groupsError ? ` ${inputId('groups')}-err` : ''}`} onChange={(e) => setOwn('groups', e.target.value)} />
        </Field>
        <label className="ed-mg-check ed-mg-check--block">
          <input id={inputId('default')} type="checkbox" checked={form.default} onChange={(e) => setForm((f) => ({ ...f, default: e.target.checked }))} />
          <span>
            <strong>{t('dash.manage.accounts.default')}</strong>
            <span className="ed-mg-quiet">{t('dash.manage.accounts.default_hint')}</span>
          </span>
        </label>

        {tested && <TestLine result={tested} />}

        <div className="ed-mg-actions">
          <button type="button" className="lx-btn lx-btn--ghost ed-btn" onClick={closeSheet} disabled={busy !== null}>{t('dash.manage.confirm.cancel')}</button>
          <span className="ed-mg-actions__grow" />
          {schema.test && (
            <BusyButton className="lx-btn lx-btn--secondary ed-btn" icon="shield" busy={busy === 'test'} disabled={busy !== null} onClick={() => void test()}>{t('dash.manage.accounts.test')}</BusyButton>
          )}
          <BusyButton type="submit" className="lx-btn lx-btn--primary ed-btn" busy={busy === 'save'} disabled={busy !== null}>{t(editing ? 'dash.manage.accounts.save' : 'dash.manage.accounts.add')}</BusyButton>
        </div>
      </form>
    </Sheet>
  )
}
