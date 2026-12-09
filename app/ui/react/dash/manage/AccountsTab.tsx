// The accounts tab: per connector the shared accounts (address and credentials
// the connector fetches its data with), and the actions on them. The list of
// connectors comes from the host (`GET /connectors`); the accounts themselves
// live in each connector plugin and are read and changed through its own routes
// (`accounts_api.base`), under the connector's own permission.
import React from 'react'
import { useTranslation } from 'react-i18next'
import { dashApi } from '../api'
import type { AccountField, AccountItem, AccountSchema, AccountsApi, ConnectorInfo } from '../types'
import { openSheet, showToast } from '../uiState'
import { AccountSheet, TestLine, useConnectorText } from './AccountSheet'
import type { TestResult } from './AccountSheet'
import { toApiError, useRemote } from './hooks'
import { MIcon } from './icons'
import { BusyButton, LoadError, Skeleton, Time, confirmAction, errorKey } from './ui'

type Busy = 'test' | 'delete'

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </>
  )
}

function AccountRow({ account, schema, namespace, manage, busy, result, onTest, onEdit, onDelete }: {
  account: AccountItem
  schema: AccountSchema
  namespace: string | null | undefined
  manage: boolean
  busy: Busy | null
  result: TestResult | undefined
  onTest: () => void
  onEdit: () => void
  onDelete: () => void
}) {
  const { t } = useTranslation('extended_dashboards')
  const text = useConnectorText(namespace)
  const value = (field: AccountField): React.ReactNode => {
    if (field.type === 'secret') {
      return account.has?.[field.key] === true ? <span>{t('dash.manage.accounts.secret_stored')}</span> : <span className="ed-mg-bad">{t('dash.manage.accounts.secret_missing')}</span>
    }
    const stored = account[field.key]
    if (field.type === 'bool') return stored === true ? t('dash.manage.accounts.yes') : t('dash.manage.accounts.no')
    return typeof stored === 'string' && stored ? <code className="ed-mg-break">{stored}</code> : <span className="ed-mg-quiet">–</span>
  }
  return (
    <li className="ed-mg-account" data-account={account.id}>
      <header className="ed-mg-account__head">
        <strong className="ed-mg-account__label">{account.label}</strong>
        <code className="ed-mg-quiet">{account.id}</code>
        {account.default === true && <span className="ed-mg-badge ed-mg-badge--ok">{t('dash.manage.accounts.is_default')}</span>}
      </header>
      {manage && (
        <dl className="ed-mg-facts ed-mg-facts--tight">
          {schema.fields.map((field) => (
            <Fact key={field.key} label={text(field.label_key, field.label) || field.key}>{value(field)}</Fact>
          ))}
          <Fact label={t('dash.manage.accounts.groups')}>
            {account.groups?.length ? account.groups.join(', ') : <span className="ed-mg-quiet">{t('dash.manage.accounts.groups_none')}</span>}
          </Fact>
          {account.updated_at ? <Fact label={t('dash.manage.accounts.updated')}><Time at={account.updated_at} /></Fact> : null}
        </dl>
      )}
      {manage && (
        <div className="ed-mg-source__actions" role="group" aria-label={t('dash.manage.accounts.actions_for', { label: account.label })}>
          {schema.test && <BusyButton className="lx-btn lx-btn--secondary ed-btn" icon="shield" busy={busy === 'test'} disabled={busy !== null} onClick={onTest}>{t('dash.manage.accounts.test')}</BusyButton>}
          <button type="button" className="lx-btn lx-btn--secondary ed-btn" disabled={busy !== null} onClick={onEdit}><MIcon name="edit" size={16} />{t('dash.manage.accounts.edit')}</button>
          <span className="ed-mg-actions__grow" />
          <BusyButton className="lx-btn lx-btn--ghost ed-btn ed-mg-danger" icon="delete" busy={busy === 'delete'} disabled={busy !== null} onClick={onDelete}>{t('dash.manage.accounts.delete')}</BusyButton>
        </div>
      )}
      {result && <TestLine result={result} />}
    </li>
  )
}

function AccountList({ connector, schema, api, onChanged }: { connector: ConnectorInfo; schema: AccountSchema; api: AccountsApi; onChanged: () => void }) {
  const { t } = useTranslation('extended_dashboards')
  const remote = useRemote(async (signal) => (await dashApi.plugin<{ accounts?: AccountItem[] }>(api.base, '/accounts', { signal })).accounts ?? [], `accounts:${api.base}`)
  const [busy, setBusy] = React.useState<Record<string, Busy | null>>({})
  const [results, setResults] = React.useState<Record<string, TestResult | undefined>>({})
  const manage = api.manage === true
  const name = connector.name ?? connector.connector

  const accounts = remote.data
  if (!accounts) {
    if (remote.error) {
      return (
        <div className="ed-mg-result ed-mg-result--bad" role="alert">
          <MIcon name="warning_shape" size={18} />
          <div className="ed-mg-result__body">
            <strong>{t('dash.manage.accounts.load_failed')}</strong>
            <p>{t(errorKey(remote.error))}</p>
            <p><button type="button" className="lx-btn lx-btn--secondary lx-btn--sm ed-btn" onClick={remote.reload}>{t('dash.common.retry')}</button></p>
          </div>
        </div>
      )
    }
    return <div className="ed-skel__card ed-mg-skel__row" aria-hidden="true" />
  }

  const changed = () => {
    remote.reload()
    onChanged()
  }
  const shared = accounts.filter((a) => (a.scope ?? 'shared') === 'shared')
  const taken = accounts.map((a) => a.id)
  const add = () => openSheet(<AccountSheet connector={connector} schema={schema} api={api} taken={taken} onDone={changed} />)
  const edit = (account: AccountItem) => openSheet(<AccountSheet connector={connector} schema={schema} api={api} account={account} taken={taken} onDone={changed} />)
  const test = async (account: AccountItem) => {
    setBusy((b) => ({ ...b, [account.id]: 'test' }))
    try {
      const answer = await dashApi.plugin<{ ok?: boolean; error?: string }>(api.base, '/accounts/test', { method: 'POST', body: { id: account.id }, slow: true })
      setResults((r) => ({ ...r, [account.id]: answer.ok === true ? { ok: true } : { ok: false, code: typeof answer.error === 'string' ? answer.error : 'error' } }))
    } catch (err) {
      const e = toApiError(err)
      if (e.status === 403) showToast({ tone: 'error', text: t('dash.manage.accounts.forbidden', { permission: api.permission }) })
      else setResults((r) => ({ ...r, [account.id]: { ok: false, code: e.code } }))
    } finally {
      setBusy((b) => ({ ...b, [account.id]: null }))
    }
  }
  const remove = async (account: AccountItem) => {
    const ok = await confirmAction({
      title: t('dash.manage.accounts.delete_title', { label: account.label }),
      body: (
        <>
          <p>{t('dash.manage.accounts.delete_body', { label: account.label, connector: name })}</p>
          <p>{t('dash.manage.accounts.delete_secret')}</p>
        </>
      ),
      confirm: t('dash.manage.accounts.delete_yes'),
      danger: true,
    })
    if (!ok) return
    setBusy((b) => ({ ...b, [account.id]: 'delete' }))
    try {
      await dashApi.plugin(api.base, `/accounts/${encodeURIComponent(account.id)}`, { method: 'DELETE' })
      showToast({ tone: 'ok', text: t('dash.manage.accounts.deleted', { label: account.label }) })
      setResults((r) => ({ ...r, [account.id]: undefined }))
      changed()
    } catch (err) {
      const e = toApiError(err)
      if (e.status === 403) showToast({ tone: 'error', text: t('dash.manage.accounts.forbidden', { permission: api.permission }) })
      else showToast({ tone: 'error', key: errorKey(e), detail: e.message })
    } finally {
      setBusy((b) => ({ ...b, [account.id]: null }))
    }
  }

  return (
    <>
      {shared.length === 0 ? (
        <p className="ed-mg-quiet" role="status">{t('dash.manage.accounts.empty', { connector: name })}</p>
      ) : (
        <ul className={`ed-mg-accounts${remote.loading ? ' ed-busy' : ''}`}>
          {shared.map((account) => (
            <AccountRow
              key={account.id}
              account={account}
              schema={schema}
              namespace={connector.i18n_namespace}
              manage={manage}
              busy={busy[account.id] ?? null}
              result={results[account.id]}
              onTest={() => void test(account)}
              onEdit={() => edit(account)}
              onDelete={() => void remove(account)}
            />
          ))}
        </ul>
      )}
      {manage ? (
        <div className="ed-mg-source__actions">
          <button type="button" className="lx-btn lx-btn--primary ed-btn" onClick={add}><MIcon name="plus" size={16} />{t('dash.manage.accounts.add_button')}</button>
        </div>
      ) : (
        <p className="ed-mg-quiet ed-mg-fixed"><MIcon name="lock" size={14} /> {t('dash.manage.accounts.readonly', { permission: api.permission })}</p>
      )}
    </>
  )
}

function ConnectorCard({ connector, onChanged }: { connector: ConnectorInfo; onChanged: () => void }) {
  const { t } = useTranslation('extended_dashboards')
  const schema = connector.account_schema ?? null
  const api = connector.accounts_api ?? null
  const own = connector.access?.access
  return (
    <li className="lx-card ed-mg-source" data-connector={connector.connector}>
      <header className="ed-mg-source__head">
        <span className="ed-mg-source__ic"><MIcon name="key" size={20} /></span>
        <h3 className="ed-mg-source__name">{connector.name ?? connector.connector}</h3>
        <span className="ed-mg-badge ed-mono">{connector.connector}</span>
        {connector.version && <span className="ed-mg-badge">{t('dash.manage.packs.version')} {connector.version}</span>}
        {connector.state === 'conflict' && <span className="ed-mg-badge ed-mg-badge--bad">{t('dash.manage.accounts.state_conflict')}</span>}
      </header>
      {!schema ? (
        <p className="ed-mg-quiet">{t('dash.manage.accounts.no_schema')}</p>
      ) : (
        <>
          <p className="ed-mg-quiet">
            {own === 'ok' && connector.account
              ? t('dash.manage.accounts.own_ok', { label: connector.account.label })
              : own === 'personal_required' ? t('dash.access.personal_required') : own === 'unavailable' ? t('dash.access.unavailable') : t('dash.manage.accounts.own_missing')}
          </p>
          {api ? <AccountList connector={connector} schema={schema} api={api} onChanged={onChanged} /> : <p className="ed-mg-quiet ed-mg-fixed"><MIcon name="lock" size={14} /> {t('dash.manage.accounts.elsewhere')}</p>}
        </>
      )}
    </li>
  )
}

export function AccountsTab() {
  const { t } = useTranslation('extended_dashboards')
  const remote = useRemote(async () => dashApi.connectors(), 'accounts-tab')
  const connectors = remote.data
  // The host hears about a changed account over the bus a moment after the connector stored it.
  const timer = React.useRef<number>()
  React.useEffect(() => () => window.clearTimeout(timer.current), [])
  if (!connectors) {
    if (remote.error) return <LoadError error={remote.error} starting={remote.starting} onRetry={remote.reload} />
    return (
      <Skeleton starting={remote.starting}>
        {[0, 1].map((i) => <div key={i} className="ed-skel__card ed-mg-skel__source" />)}
      </Skeleton>
    )
  }
  const changed = () => {
    remote.reload()
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => remote.reload(), 1500)
  }
  const sorted = [...connectors].sort((a, b) => Number(!a.account_schema) - Number(!b.account_schema) || a.connector.localeCompare(b.connector))
  return (
    <div className="ed-mg-sources">
      <p className="ed-mg-lead">{t('dash.manage.accounts.lead')}</p>
      {sorted.length === 0 ? (
        <p className="ed-mg-quiet" role="status">{t('dash.manage.accounts.no_connectors')}</p>
      ) : (
        <ul className="ed-mg-sourcelist">
          {sorted.map((connector) => <ConnectorCard key={connector.connector} connector={connector} onChanged={changed} />)}
        </ul>
      )}
    </div>
  )
}
