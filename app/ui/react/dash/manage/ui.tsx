// Shared pieces of the management pages.
import React from 'react'
import { useTranslation } from 'react-i18next'
import type { DashApiError } from '../api'
import { errorTextKey } from '../errors'
import { isPlainClick, manageSearch, navigateSearch } from '../location'
import type { ManageView } from '../location'
import { ValueStore } from '../kv'
import { useDialog } from '../ui/useDialog'
import { MIcon } from './icons'
import { useNow } from './hooks'
import { absoluteTime, relativeTime } from './relTime'

/** A relative time with the absolute one as its title; renders "–" without a time. */
export function Time({ at }: { at: number | null | undefined }) {
  const { i18n } = useTranslation('extended_dashboards')
  const now = useNow()
  if (!at) return <span>–</span>
  return (
    <time dateTime={new Date(at * 1000).toISOString()} title={absoluteTime(at, i18n.language)}>
      {relativeTime(at, now, i18n.language)}
    </time>
  )
}

/** A link to a management view that keeps the page (and the unsaved-changes guard) in charge. */
export function ViewLink({ view, className, children, ...rest }: { view: ManageView; className?: string; children: React.ReactNode } & Omit<React.AnchorHTMLAttributes<HTMLAnchorElement>, 'href' | 'onClick'>) {
  const href = manageSearch(view, window.location.search)
  return (
    <a
      {...rest}
      className={className}
      href={href}
      onClick={(event) => {
        if (!isPlainClick(event)) return
        event.preventDefault()
        navigateSearch(href)
      }}
    >
      {children}
    </a>
  )
}

/** A link to an address given as a query string (the dashboard, the overview). */
export function SearchLink({ search, className, children }: { search: string; className?: string; children: React.ReactNode }) {
  return (
    <a
      className={className}
      href={search}
      onClick={(event) => {
        if (!isPlainClick(event)) return
        event.preventDefault()
        navigateSearch(search)
      }}
    >
      {children}
    </a>
  )
}

export function StateBlock({ icon, title, children, tone, role = 'status' }: { icon: string; title: string; children?: React.ReactNode; tone?: 'error'; role?: 'status' | 'alert' }) {
  return (
    <div className={`ed-state ed-mg-state${tone ? ` ed-mg-state--${tone}` : ''}`} role={role}>
      <MIcon name={icon} size={28} />
      <h2>{title}</h2>
      {children}
    </div>
  )
}

/** Text for a failed request: a management code first, then the runtime's own table. */
const MANAGE_CODES = new Set([
  'conflict', 'invalid_document', 'read_only', 'write_failed', 'invalid_source', 'invalid_secret', 'invalid_path', 'sync_failed',
  'no_credential', 'revision_required', 'limit', 'not_found', 'invalid', 'too_large', 'not_ready', 'network', 'timeout', 'forbidden',
  'invalid_body', 'source_busy',
])

export function errorKey(err: { code: string; status: number }): string {
  if (MANAGE_CODES.has(err.code)) return `dash.manage.errors.${err.code}`
  return errorTextKey(err.code, err.status)
}

/** A failed load: forbidden, starting up, or trouble, with the next step. */
export function LoadError({ error, starting, onRetry, back }: { error: DashApiError; starting?: boolean; onRetry: () => void; back?: React.ReactNode }) {
  const { t } = useTranslation('extended_dashboards')
  if (error.status === 403 || error.status === 401) return <Forbidden />
  const icon = error.status === 0 ? 'wifi_off' : 'error'
  return (
    <StateBlock icon={icon} title={t(error.code === 'not_ready' ? 'dash.manage.state.starting_title' : error.code === 'source_busy' ? 'dash.manage.state.busy_title' : 'dash.manage.state.error_title')} tone="error" role="alert">
      <p>{t(errorKey(error))}</p>
      {starting && <p>{t('dash.manage.state.starting_body')}</p>}
      <div className="ed-mg-actions ed-mg-actions--center">
        <button type="button" className="lx-btn lx-btn--primary ed-btn" onClick={onRetry}>{t('dash.common.retry')}</button>
        {back}
      </div>
    </StateBlock>
  )
}

export function Forbidden() {
  const { t } = useTranslation('extended_dashboards')
  return (
    <StateBlock icon="lock" title={t('dash.manage.forbidden.title')}>
      <p>{t('dash.manage.forbidden.body')}</p>
      <SearchLink search="?overview=1" className="lx-btn lx-btn--secondary ed-btn">{t('dash.manage.forbidden.back')}</SearchLink>
    </StateBlock>
  )
}

/** A labelled form field; `error` is shown under the control and wired to it. */
export function Field({ id, label, hint, error, children, optional }: { id: string; label: string; hint?: React.ReactNode; error?: string | null; children: React.ReactNode; optional?: boolean }) {
  const { t } = useTranslation('extended_dashboards')
  return (
    <div className={`ed-mg-field${error ? ' ed-mg-field--bad' : ''}`}>
      <label className="lx-label" htmlFor={id}>
        {label}
        {optional && <span className="ed-mg-optional"> {t('dash.manage.form.optional')}</span>}
      </label>
      {children}
      {hint && <p className="ed-mg-hint" id={`${id}-hint`}>{hint}</p>}
      {error && <p className="ed-mg-fielderr" id={`${id}-err`} role="alert"><MIcon name="error_shape" size={14} />{error}</p>}
    </div>
  )
}

/** The button that starts a request: shows progress and cannot be pressed twice. */
export function BusyButton({ busy, icon, className = 'lx-btn lx-btn--secondary ed-btn', children, ...rest }: { busy?: boolean; icon?: string; className?: string; children: React.ReactNode } & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button type="button" {...rest} className={className} disabled={busy || rest.disabled} aria-busy={busy || undefined}>
      {busy ? <MIcon name="progress" size={16} className="ed-spin" /> : icon ? <MIcon name={icon} size={16} /> : null}
      {children}
    </button>
  )
}

// ─── Confirm dialog with its own wording ─────────────────────────────────────
// The runtime's confirm dialog asks "really switch?"; destructive actions here
// need to name what they destroy and what the button does.

export interface ConfirmOptions {
  title: string
  body: React.ReactNode
  confirm: string
  cancel?: string
  danger?: boolean
}
interface Pending extends ConfirmOptions { resolve: (ok: boolean) => void }
const confirmStore = new ValueStore<Pending | null>(null)

export function confirmAction(options: ConfirmOptions): Promise<boolean> {
  confirmStore.get()?.resolve(false)
  return new Promise((resolve) => {
    const pending: Pending = {
      ...options,
      resolve: (ok) => {
        if (confirmStore.get() === pending) confirmStore.set(null)
        resolve(ok)
      },
    }
    confirmStore.set(pending)
  })
}

function ConfirmDialog({ pending }: { pending: Pending }) {
  const { t } = useTranslation('extended_dashboards')
  const ref = React.useRef<HTMLDivElement>(null)
  useDialog(ref, () => pending.resolve(false))
  const id = React.useId()
  return (
    <div className="ed-layer" data-ed-layer>
      <div className="ed-scrim" onClick={() => pending.resolve(false)} />
      <div ref={ref} className="ed-dialog" role="alertdialog" aria-modal="true" aria-labelledby={`${id}-t`} aria-describedby={`${id}-b`} tabIndex={-1}>
        <h3 id={`${id}-t`}>{pending.title}</h3>
        <div id={`${id}-b`} className="ed-mg-dialogbody">{pending.body}</div>
        <div className="ed-dialog__row">
          <button type="button" className="lx-btn lx-btn--secondary ed-btn" data-autofocus={pending.danger ? true : undefined} onClick={() => pending.resolve(false)}>
            {pending.cancel ?? t('dash.manage.confirm.cancel')}
          </button>
          <button type="button" className={`lx-btn ${pending.danger ? 'lx-btn--danger' : 'lx-btn--primary'} ed-btn`} data-autofocus={pending.danger ? undefined : true} onClick={() => pending.resolve(true)}>
            {pending.confirm}
          </button>
        </div>
      </div>
    </div>
  )
}

/** Renders the question asked with `confirmAction`. One per page. */
export function ConfirmHost() {
  const pending = React.useSyncExternalStore(confirmStore.subscribe, confirmStore.get)
  if (!pending) return null
  return (
    <div className="ed-mg-confirmhost">
      <ConfirmDialog pending={pending} />
    </div>
  )
}

/** Answer any open question with "no" (page change, unmount). */
export const cancelConfirm = (): void => confirmStore.get()?.resolve(false)

/** Count with its noun, in the language of the page. */
export function useNumber() {
  const { i18n } = useTranslation('extended_dashboards')
  return React.useMemo(() => new Intl.NumberFormat(i18n.language), [i18n.language])
}
