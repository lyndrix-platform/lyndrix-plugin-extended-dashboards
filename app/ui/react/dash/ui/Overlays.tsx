// The overlay layer of the page: the open sheet, the confirm question and the
// toast. Rendered by each layout inside its own coordinate space (the scaled
// stage, or the fixed page of the grid layout).
import React from 'react'
import { useTranslation } from 'react-i18next'
import { Icon } from '../icons'
import { answerConfirm, dismissToast, useConfirm, useSheet, useToast } from '../uiState'
import { FeatureLayer } from '../features/FeatureLayer'
import { useDialog } from './useDialog'

function ConfirmDialog({ name }: { name: string }) {
  const { t } = useTranslation('extended_dashboards')
  const dialog = React.useRef<HTMLDivElement>(null)
  useDialog(dialog, () => answerConfirm(false))
  return (
    <div className="ed-layer" data-ed-layer>
      <div className="ed-scrim" onClick={() => answerConfirm(false)} />
      <div ref={dialog} className="ed-dialog" role="alertdialog" aria-modal="true" aria-labelledby="ed-confirm-title" aria-describedby="ed-confirm-body" tabIndex={-1}>
        <h3 id="ed-confirm-title">{t('dash.confirm.title')}</h3>
        <p id="ed-confirm-body">{t('dash.confirm.body', { name })}</p>
        <div className="ed-dialog__row">
          <button type="button" className="lx-btn lx-btn--secondary ed-btn" onClick={() => answerConfirm(false)}>{t('dash.confirm.no')}</button>
          <button type="button" className="lx-btn lx-btn--primary ed-btn" data-autofocus onClick={() => answerConfirm(true)}>{t('dash.confirm.yes')}</button>
        </div>
      </div>
    </div>
  )
}

function ToastView() {
  const { t } = useTranslation('extended_dashboards')
  const toast = useToast()
  if (!toast) return null
  const text = toast.text ?? (toast.key ? t(toast.key, toast.params) : '')
  return (
    <div className={`ed-toast ed-toast--${toast.tone}`} role={toast.tone === 'error' ? 'alert' : 'status'}>
      <Icon name={toast.tone === 'error' ? 'error' : toast.tone === 'ok' ? 'check_circle' : 'info'} size={20} />
      <div className="ed-toast__text">
        <span>{text}</span>
        {toast.detail && <span className="ed-toast__detail">{toast.detail}</span>}
      </div>
      <button type="button" className="ed-iconbtn ed-iconbtn--quiet" onClick={dismissToast} aria-label={t('dash.common.close')}>
        <Icon name="close" size={18} />
      </button>
    </div>
  )
}

export function Overlays({ features = false }: { features?: boolean } = {}) {
  const sheet = useSheet()
  const confirm = useConfirm()
  const Content = typeof sheet?.content === 'function' ? sheet.content : null
  return (
    <div className="ed-overlays">
      {features && <FeatureLayer />}
      {sheet && (Content ? <Content key={sheet.id} /> : <React.Fragment key={sheet.id}>{sheet.content as React.ReactNode}</React.Fragment>)}
      {confirm && <ConfirmDialog name={confirm.name} />}
      <ToastView />
    </div>
  )
}
