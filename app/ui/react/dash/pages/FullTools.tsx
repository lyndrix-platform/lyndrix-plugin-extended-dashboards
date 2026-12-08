// The tools of the stage in fullscreen: link badge, view switcher, leave
// button. They sit at the right end of the stage's header strip (see
// layout/Stage.tsx), so nothing floats over the stage. The grid layout keeps
// its dock (DashboardPage).
import React from 'react'
import { useTranslation } from 'react-i18next'
import { Icon } from '../icons'
import { useLink } from '../store'
import type { ViewDoc } from '../types'

export function LinkBadge() {
  const { t } = useTranslation('extended_dashboards')
  const link = useLink()
  if (link.phase === 'open' || link.phase === 'unavailable') return null
  return (
    <span className="ed-badge" role="status">
      <Icon name={link.phase === 'connecting' ? 'progress' : 'wifi_off'} size={14} className={link.phase === 'connecting' ? 'ed-spin' : undefined} />
      {t(link.phase === 'connecting' ? 'dash.link.connecting' : 'dash.link.retrying')}
    </span>
  )
}

interface Props {
  views: ViewDoc[]
  current: string
  onPick: (id: string) => void
  /** a kiosk has no way out on purpose */
  kiosk: boolean
  onLeave: () => void
}

export function FullTools({ views, current, onPick, kiosk, onLeave }: Props) {
  const { t } = useTranslation('extended_dashboards')
  const link = useLink()
  return (
    <>
      <LinkBadge />
      {link.phase === 'unavailable' && <span className="ed-badge"><Icon name="cloud_off" size={14} />{t('dash.link.static')}</span>}
      {views.length > 1 && (
        <div className="ed-tools__views" role="group" aria-label={t('dash.page.views')}>
          {views.map((v) => (
            <button
              key={v.id}
              type="button"
              className={`ed-tools__btn${v.icon ? ' ed-tools__btn--icon' : ''}`}
              aria-pressed={v.id === current}
              aria-label={v.icon ? v.title : undefined}
              title={v.icon ? v.title : undefined}
              onClick={() => onPick(v.id)}
            >
              {v.icon ? <Icon name={v.icon} size={20} /> : v.title}
            </button>
          ))}
        </div>
      )}
      {!kiosk && (
        <button type="button" className="ed-iconbtn" onClick={onLeave} aria-label={t('dash.page.leave_full')} title={t('dash.page.leave_full')}>
          <Icon name="fullscreen_exit" size={20} />
        </button>
      )}
    </>
  )
}
