// The `safety` feature: the smoke alarm over the whole stage, and the small
// flame badge other cards can show.
import React from 'react'
import { useTranslation } from 'react-i18next'
import type { FeatureProps } from '../../contract'
import { nameOf } from '../../format'
import { Icon } from '../../icons'
import { entityStore } from '../../store'
import { useDialog } from '../../ui/useDialog'
import { firingIds } from './logic'
import type { SmokeLevel } from './logic'
import { useFiring, useSafety, useSmokeLevel } from './hooks'

const SMOKE_ICON: Record<SmokeLevel, string> = { fire: 'local_fire_department', problem: 'warning', ok: 'local_fire_department', none: '' }

/** A small round flame: green while every detector is fine, amber for a problem, red for smoke. Nothing without detectors. */
export function SmokeBadge({ features }: { features: Record<string, unknown> }) {
  const { t } = useTranslation('extended_dashboards')
  const level = useSmokeLevel(features)
  if (level === 'none') return null
  return (
    <span className={`ed-smoke-badge ed-smoke-badge--${level} ed-live`} role="img" aria-label={t(`smoke.summary.${level}`)}>
      <Icon name={SMOKE_ICON[level]} size={16} />
    </span>
  )
}

function Alarm({ where, onSeen }: { where: string[]; onSeen: () => void }) {
  const { t } = useTranslation('extended_dashboards')
  const dialog = React.useRef<HTMLDivElement>(null)
  useDialog(dialog, onSeen)
  const titleId = React.useId()
  return (
    <div className="ed-fire-layer" data-ed-layer>
      <div ref={dialog} className="ed-fire" role="alertdialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1}>
        <div className="ed-fire__glow" aria-hidden="true" />
        <Icon name="local_fire_department" size={96} />
        <h2 id={titleId}>{t('smoke.alarm_title')}</h2>
        <p>{where.join(' · ')}</p>
        <button type="button" className="ed-fire__seen" data-autofocus onClick={onSeen}>{t('smoke.seen')}</button>
      </div>
    </div>
  )
}

/**
 * Smoke: the whole screen, over the night view too. "Gesehen" hides it until a
 * detector goes off again (a new trigger has a new timestamp).
 */
export function Safety({ dashboard }: FeatureProps) {
  const safety = useSafety(dashboard.features)
  const firing = useFiring(dashboard.features)
  const [seen, setSeen] = React.useState('')
  if (!safety || !firing || firing === seen) return null
  const rooms = dashboard.cards('room')
  const where = firingIds(firing).map((id) => {
    const detector = safety.smoke.find((d) => d.entity === id)
    const room = detector?.room ? rooms.find((card) => card.id === detector.room)?.name : undefined
    return room ?? detector?.name ?? nameOf(id, entityStore.get(id))
  })
  return <Alarm where={where} onSeen={() => setSeen(firing)} />
}
