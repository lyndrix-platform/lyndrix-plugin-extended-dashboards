// `timer` — running timers with presets and an own duration. Timers arrive as
// stream events (`useTimers`), nothing here polls; a countdown is derived from
// the server's clock once a second while a timer runs.
import React from 'react'
import type { TimerItem } from '../types'
import type { CardDefinition, CardProps } from '../contract'
import { toastError } from '../actions'
import { countdownText } from '../../lib/format'
import { Icon } from '../icons'
import { createTimer, deleteTimer, serverNow, useTimers } from '../hostApi'
import { useDashboardContext } from '../context'
import { useTicking } from '../ticker'
import { useWords } from '../useWords'
import { createTimerFor, readClient } from './side/client'
import { useScrollEdges } from './side/scrollEdges'
import { durationText, stepMinutes, MAX_CUSTOM_MINUTES, PRESET_MINUTES } from './side/timerMath'
import schema from './schemas'

// The stage column has the height of its content, so it lists a few; a grid cell scrolls, so it lists more.
const MAX_TIMERS_STAGE = 3
const MAX_TIMERS_GRID = 8
// The server lists a finished timer for ten minutes; the card drops it on its
// own after that, without waiting for the next timer event.
const DONE_VISIBLE_MS = 10 * 60 * 1000
const RING = 2 * Math.PI * 12

function TimerRow({ timer, readonly }: { timer: TimerItem; readonly: boolean }) {
  const { t } = useWords()
  // Remaining whole seconds: the row re-renders once a second while it runs
  // and not at all once it is done.
  const remaining = useTicking(() => {
    const ms = timer.ends_at * 1000 - serverNow()
    return ms < -DONE_VISIBLE_MS ? -1 : Math.max(0, Math.ceil(ms / 1000))
  })
  if (remaining < 0) return null
  const done = remaining === 0
  const fraction = done ? 1 : 1 - remaining / Math.max(1, timer.duration_seconds)
  return (
    <li className={`ed-tm__row${done ? ' ed-tm__row--done' : ''}`}>
      <svg className="ed-tm__ring" viewBox="0 0 30 30" aria-hidden="true">
        <circle cx="15" cy="15" r="12" fill="none" stroke="var(--ed-soft)" strokeWidth="3" />
        <circle
          cx="15" cy="15" r="12" fill="none" strokeWidth="3" strokeLinecap="round"
          stroke={done ? 'var(--ed-ok)' : 'var(--ed-warn)'}
          strokeDasharray={RING} strokeDashoffset={RING * (1 - fraction)} transform="rotate(-90 15 15)"
        />
      </svg>
      <span className="ed-tm__name ed-clip">{timer.label}</span>
      <span className="ed-tm__value ed-num" role="timer">{done ? t('timers.done') : countdownText(remaining * 1000)}</span>
      {!readonly && (
        <button type="button" className="ed-tap ed-tm__x" onClick={() => deleteTimer(timer.id).catch(toastError)} aria-label={t(done ? 'timers.dismiss' : 'timers.cancel', { name: timer.label })}>
          <Icon name="close" size={18} />
        </button>
      )}
    </li>
  )
}

function Timer({ config, readonly }: CardProps) {
  const { t } = useWords()
  const timers = useTimers()
  const { skin } = useDashboardContext()
  const client = React.useMemo(readClient, [])
  const [starting, setStarting] = React.useState(false)
  // Own duration: null = the presets show, a number = the stepper shows.
  const [custom, setCustom] = React.useState<number | null>(null)
  const start = (minutes: number) => {
    setStarting(true)
    setCustom(null)
    const label = minutes < 60 ? t('timers.preset_label', { minutes }) : durationText(minutes, t)
    // Names the tablet when `?client=` is known; an unknown one is refused with 404 and the timer repeated without it.
    createTimerFor(client, (clientId) => createTimer(label, minutes * 60, clientId))
      .catch(toastError)
      .finally(() => setStarting(false))
  }
  const shown = timers.slice(0, skin === 'grid' ? MAX_TIMERS_GRID : MAX_TIMERS_STAGE)
  const [listRef, edges] = useScrollEdges<HTMLUListElement>(shown.length)
  return (
    <div className="ed-tm">
      <h3 className="ed-card__title ed-tm__h">
        <Icon name="timer" size={16} />
        <span className="ed-clip">{config.name || t('timers.title')}</span>
        {timers.length > shown.length && <span className="ed-tm__more ed-num">{t('timers.more', { count: timers.length - shown.length })}</span>}
      </h3>
      <ul ref={listRef} className="ed-tm__list" data-edges={edges}>
        {shown.map((timer) => <TimerRow key={timer.id} timer={timer} readonly={readonly} />)}
      </ul>
      {shown.length === 0 && <div className="ed-sidequiet">{t('timers.empty')}</div>}
      {readonly ? null : custom === null ? (
        <div className="ed-tm__presets ed-tm__presets--5" role="group" aria-label={t('timers.start')}>
          {PRESET_MINUTES.map((minutes) => (
            <button key={minutes} type="button" className="ed-tap ed-tm__preset ed-num" disabled={starting} onClick={() => start(minutes)}>
              {t('timers.preset', { minutes })}
            </button>
          ))}
          <button type="button" className="ed-tap ed-tm__preset" disabled={starting} aria-label={t('timers.custom')} onClick={() => setCustom(20)}>
            <Icon name="add" size={18} />
          </button>
        </div>
      ) : (
        <div className="ed-tm__presets ed-tm__stepper" role="group" aria-label={t('timers.custom')}>
          <button type="button" className="ed-tap ed-tm__preset" aria-label={t('timers.less')} disabled={custom <= 1} onClick={() => setCustom(stepMinutes(custom, false))}>
            <Icon name="remove" size={18} />
          </button>
          <output className="ed-tm__stepv ed-num" aria-live="polite">{durationText(custom, t)}</output>
          <button type="button" className="ed-tap ed-tm__preset" aria-label={t('timers.more_time')} disabled={custom >= MAX_CUSTOM_MINUTES} onClick={() => setCustom(stepMinutes(custom, true))}>
            <Icon name="add" size={18} />
          </button>
          <button type="button" className="ed-tap ed-tm__preset ed-tm__preset--go" disabled={starting} onClick={() => start(custom)}>
            {t('timers.go')}
          </button>
          <button type="button" className="ed-tap ed-tm__preset" aria-label={t('common.close')} onClick={() => setCustom(null)}>
            <Icon name="close" size={18} />
          </button>
        </div>
      )}
    </div>
  )
}

export const timer: CardDefinition = { component: Timer, schema: schema('timer'), ownTitle: true, grow: 0, size: () => ({ columns: 4, rows: 3 }) }
