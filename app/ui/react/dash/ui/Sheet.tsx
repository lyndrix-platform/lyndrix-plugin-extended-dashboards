// The shared popup frame. Every popup of the new runtime (more-info, a room,
// the covers panel, …) uses this one: scrim, title row with icon, close
// button, Escape, focus moving in and returning, `role="dialog"`, the page
// behind inert, the body scrolling inside. It sits in the overlay layer of
// the layout, so in the stage layout it scales with the stage.
import React from 'react'
import { useTranslation } from 'react-i18next'
import { Icon } from '../icons'
import { closeSheet } from '../uiState'
import { useDialog } from './useDialog'

export interface SheetProps {
  title: string
  /** Material-Symbol name */
  icon: string
  /** `wide` (up to 1140 px) for rooms and panels, `mid` (720 px) for simple popups */
  size?: 'wide' | 'mid'
  /** extra controls in the title row, before the close button */
  head?: React.ReactNode
  /** defaults to `closeSheet()` */
  onClose?: () => void
  children: React.ReactNode
}

export function Sheet({ title, icon, size = 'wide', head, onClose = closeSheet, children }: SheetProps) {
  const { t } = useTranslation('extended_dashboards')
  const dialog = React.useRef<HTMLDivElement>(null)
  useDialog(dialog, onClose)
  const titleId = React.useId()
  return (
    <div className="ed-layer" data-ed-layer>
      <div className="ed-scrim" onClick={onClose} />
      <div ref={dialog} className={`ed-sheet ed-sheet--${size}`} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1}>
        <div className="ed-sheet__head">
          <span className="ed-sheet__ic"><Icon name={icon} size={22} /></span>
          <h2 id={titleId} className="ed-clip">{title}</h2>
          {head}
          <button type="button" className="ed-iconbtn ed-sheet__x" onClick={onClose} aria-label={t('dash.common.close')}>
            <Icon name="close" size={22} />
          </button>
        </div>
        <div className="ed-sheet__body">{children}</div>
      </div>
    </div>
  )
}

/** A titled group inside a sheet. */
export function Section({ title, icon, children, className }: { title: string; icon?: string; children: React.ReactNode; className?: string }) {
  return (
    <section className={`ed-sec${className ? ` ${className}` : ''}`}>
      <h3 className="ed-sec__h">{icon && <Icon name={icon} size={16} />}<span className="ed-clip">{title}</span></h3>
      {children}
    </section>
  )
}
