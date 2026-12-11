// `jarvis` — the voice assistant: state, mute, the last exchange. The
// satellite (microphone, socket, playback) is lib/jarvis.ts; it runs once per
// page while at least one jarvis card is mounted (side/jarvisRun.ts).
import React from 'react'
import { useDashboardContext } from '../context'
import type { CardDefinition } from '../contract'
import { Icon } from '../icons'
import { reconnectJarvis, setJarvisMuted, useJarvis } from '../../lib/jarvis'
import { useTicking } from '../ticker'
import { useWords } from '../useWords'
import { acquireJarvis } from './side/jarvisRun'
import schema from './schemas'

// The last exchange stays readable for a while, then the card goes quiet again.
const TURN_VISIBLE_MS = 10 * 60 * 1000
// Errors the client does not retry on its own get a button.
export const JARVIS_MANUAL_REASONS: ReadonlySet<string> = new Set(['superseded', 'proto', 'mic_denied', 'mic_failed', 'auth'])
const LIVE: Record<string, string> = {
  idle: 'mic', listening: 'mic', followup: 'mic', recording: 'mic', thinking: 'progress', speaking: 'speaker', muted: 'mic_off',
}

function Jarvis() {
  const { t } = useWords()
  const { skin } = useDashboardContext()
  const view = useJarvis()
  React.useEffect(() => acquireJarvis(), [])
  const turnFresh = useTicking(() => !!view.turn && Date.now() - view.turn.at < TURN_VISIBLE_MS)
  const online = view.phase in LIVE
  // The server rests in `listening` (waiting for the wake word); right after an
  // answer it keeps listening for a follow-up without one.
  const phase = view.muted && online ? 'muted' : view.followup && view.phase === 'listening' ? 'followup' : view.phase
  const surface = `ed-card ed-jv${skin === 'grid' ? ' lx-card' : ''}`

  if (!online) {
    const error = view.phase === 'error'
    const title = error
      ? t('jarvis.error')
      : view.phase === 'connecting' && !view.reason ? t('jarvis.state.connecting') : t('jarvis.offline')
    const hint = view.detail
      ?? (view.reason === 'forbidden'
        ? t('dash.jarvis.forbidden')
        : view.reason ? t(`jarvis.reason.${view.reason}`, { defaultValue: t('jarvis.offline_hint') }) : t('jarvis.offline_hint'))
    return (
      <section className={`${surface} ed-jv--off${error ? ' ed-jv--err' : ''}`}>
        <div className="ed-jv__top">
          <div className="ed-jv__orb"><Icon name={error ? 'error' : 'mic_off'} size={22} /></div>
          <div className="ed-jv__txt">
            <b className="ed-clip">{title}</b>
            <span className="ed-jv__hint" role="status">{hint}</span>
          </div>
          {error && view.reason && JARVIS_MANUAL_REASONS.has(view.reason) && (
            <button type="button" className="ed-tap ed-jv__btn" onClick={reconnectJarvis}>{t('jarvis.reconnect')}</button>
          )}
        </div>
      </section>
    )
  }

  return (
    <section className={`${surface} ed-jv--${phase}`}>
      <div className="ed-jv__top">
        <div className={`ed-jv__orb ed-jv__orb--${phase}`}>
          <Icon name={LIVE[phase]} size={22} className={phase === 'thinking' ? 'ed-spin' : undefined} />
        </div>
        <div className="ed-jv__txt">
          <b className="ed-clip">{t('jarvis.title')}</b>
          <span className="ed-clip" role="status">{t(`jarvis.state.${phase}`)}</span>
        </div>
        <button
          type="button"
          className={`ed-iconbtn ed-jv__mute${view.muted ? ' ed-jv__mute--on' : ''}`}
          aria-pressed={view.muted}
          aria-label={t(view.muted ? 'jarvis.unmute' : 'jarvis.mute')}
          onClick={() => setJarvisMuted(!view.muted)}
        >
          <Icon name={view.muted ? 'mic_off' : 'mic'} size={20} />
        </button>
      </div>
      {view.needsTap && <div className="ed-jv__note">{t('jarvis.tap_audio')}</div>}
      {turnFresh && view.turn && (
        <div className="ed-jv__turn">
          {view.turn.question && <q className="ed-jv__q ed-clip">{view.turn.question}</q>}
          {view.turn.answer && <p className="ed-jv__a">{view.turn.answer}</p>}
        </div>
      )}
    </section>
  )
}

export const jarvis: CardDefinition = {
  component: Jarvis,
  schema: schema('jarvis'),
  chrome: false,
  ownTitle: true,
  grow: 0,
  size: () => ({ columns: 4, rows: 2 }),
}
