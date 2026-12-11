// `pin` — approve the voice assistant of this tablet for a few minutes with a
// PIN. The keypad is the shell's `PinDialog`, the approval comes from the PIN
// approval plugin, and the voice socket (lib/jarvis.ts, lib/elevation.ts)
// carries it. Every action towards the voice server is a tap on this card.
import React from 'react'
import { useDashboardContext } from '../context'
import type { CardDefinition, CardProps } from '../contract'
import { Icon } from '../icons'
import { serverNow } from '../store'
import { useTicking } from '../ticker'
import { useWords } from '../useWords'
import { countdownText } from '../../lib/format'
import { elevation } from '../../lib/elevation'
import type { Approval, ElevationView } from '../../lib/elevation'
import { reconnectJarvis, setJarvisMuted, useJarvis } from '../../lib/jarvis'
import { JARVIS_MANUAL_REASONS } from './jarvis'
import { clearDialogError, pinStore, refreshStatus, revoke, submitPin } from './pin/controller'
import { cardView } from './pin/logic'
import type { CardView } from './pin/logic'
import { acquireJarvis } from './side/jarvisRun'
import { readClient } from './side/client'
import schema from './schemas'

const STATUS_MS = 30_000
/** A question's buttons react this long after it appeared: a tap meant for something else must not answer it. */
export const ARM_MS = 800

interface PinDialogProps {
  title: React.ReactNode
  onSubmit: (pin: string) => void
  onClose: () => void
  error?: string | null
  lockedUntil?: number | null
  busy?: boolean
  labels?: Record<string, string>
}

/** The shell's keypad; null on a shell that is older than it. */
const shellPinDialog = (): React.ComponentType<PinDialogProps> | null =>
  (window as unknown as { __lyndrix_ui?: { PinDialog?: React.ComponentType<PinDialogProps> } }).__lyndrix_ui?.PinDialog ?? null

function Question({ entry, waiting }: { entry: Approval; waiting: number }) {
  const { t } = useWords()
  const [armed, setArmed] = React.useState(false)
  const box = React.useRef<HTMLDivElement>(null)
  React.useEffect(() => {
    // A new question is read from the top, even when the card was scrolled down to its buttons.
    const card = box.current?.closest('.ed-pin')
    if (card) card.scrollTop = 0
    const timer = setTimeout(() => setArmed(true), ARM_MS)
    return () => clearTimeout(timer)
  }, [])
  return (
    <div ref={box} className="ed-pin__ask" role="group" aria-label={t('dash.pin.ask.title')}>
      <b role="status">
        {t('dash.pin.ask.title')}
        {waiting > 0 && <span className="ed-pin__more"> {t('dash.pin.ask.more', { count: waiting })}</span>}
      </b>
      {entry.replaced && <p className="ed-pin__warn" role="alert">{t('dash.pin.ask.changed')}</p>}
      <p className="ed-pin__text">{entry.text}</p>
      {entry.denyOnly && <p className="ed-pin__warn">{t(`dash.pin.ask.${entry.denyOnly}`)}</p>}
      <div className="ed-pin__row">
        <button type="button" className="ed-tap ed-pin__btn" disabled={!armed} onClick={() => elevation.decide(entry, 'deny')}>
          {t('dash.pin.ask.deny')}
        </button>
        <button
          type="button"
          className="ed-tap ed-pin__btn ed-pin__btn--go"
          disabled={!armed || entry.denyOnly !== null}
          onClick={() => elevation.decide(entry, 'approve')}
        >
          {t('dash.pin.ask.approve')}
        </button>
      </div>
    </div>
  )
}

function Unlocked({ until, link, readonly }: { until: number; link: ElevationView; readonly: boolean }) {
  const { t } = useWords()
  const { phase } = useJarvis()
  // The voice server drops a `talk` while it is busy.
  const busy = phase === 'recording' || phase === 'thinking' || phase === 'speaking'
  const remaining = useTicking(() => Math.max(0, Math.ceil((until * 1000 - serverNow()) / 1000)))
  const question = link.approvals[0]
  return (
    <>
      <div className="ed-pin__remaining">
        <span>{t('dash.pin.remaining')}</span>
        <b className="ed-num" role="timer">{countdownText(remaining * 1000)}</b>
      </div>
      {!readonly && question && <Question key={question.seq} entry={question} waiting={link.approvals.length - 1} />}
      {!readonly && link.transcript && (
        <div className="ed-pin__heard">
          <q className="ed-pin__text" role="status">{link.transcript.text}</q>
          {link.transcript.truncated && <p className="ed-pin__warn">{t('dash.pin.truncated_heard')}</p>}
          <div className="ed-pin__row">
            <button type="button" className="ed-tap ed-pin__btn" onClick={() => elevation.cancelTranscript(link.transcript!.id)}>
              {t('dash.pin.cancel')}
            </button>
            <button
              type="button"
              className="ed-tap ed-pin__btn ed-pin__btn--go"
              disabled={link.transcript.truncated}
              onClick={() => elevation.sendTranscript(link.transcript!.id)}
            >
              {t('dash.pin.send')}
            </button>
          </div>
        </div>
      )}
      <div className="ed-pin__row">
        {!readonly && !link.transcript && (
          <button type="button" className="ed-tap ed-pin__btn ed-pin__btn--go" disabled={link.talking || busy} onClick={() => elevation.talk()}>
            <Icon name="mic" size={20} />
            <span role="status">{t(link.talking ? 'dash.pin.listening' : 'dash.pin.talk')}</span>
          </button>
        )}
        <button type="button" className="ed-tap ed-pin__btn" onClick={() => elevation.lock()}>
          <Icon name="lock" size={20} />
          {t('dash.pin.lock')}
        </button>
      </div>
    </>
  )
}

/** The status line under the title. */
function useHint(view: CardView, lockedLeft: number): string {
  const { t } = useWords()
  const voice = useJarvis()
  switch (view.kind) {
    case 'old_shell': return t('dash.pin.old_shell')
    case 'no_client': return t('jarvis.reason.no_client')
    case 'elevated': return t('dash.pin.unlocked')
    case 'activating': return t('dash.pin.activating')
    case 'readonly': return t('dash.pin.readonly')
    case 'loading': return t('dash.pin.loading')
    case 'error': return t(`dash.pin.error.${view.failure}`)
    case 'not_configured': return t('dash.pin.error.not_configured')
    case 'disabled': return t('dash.pin.error.disabled')
    case 'lockout_all': return t('dash.pin.locked_all')
    case 'lockout': return t('dash.pin.locked_out', { time: countdownText(lockedLeft * 1000) })
    case 'ready': return t('dash.pin.locked')
    case 'voice':
      if (view.why === 'off' || view.why === 'error') {
        if (voice.detail) return voice.detail
        if (voice.reason === 'forbidden') return t('dash.jarvis.forbidden')
        return voice.reason ? t(`jarvis.reason.${voice.reason}`, { defaultValue: t('jarvis.offline_hint') }) : t('dash.pin.voice.connecting')
      }
      return t(`dash.pin.voice.${view.why}`)
  }
}

function Pin({ config, readonly }: CardProps) {
  const { t, lang } = useWords()
  const { skin } = useDashboardContext()
  const PinDialog = shellPinDialog()
  const [client] = React.useState(readClient)
  const state = React.useSyncExternalStore(pinStore.subscribe, pinStore.get)
  const link = React.useSyncExternalStore(elevation.view.subscribe, elevation.view.get)
  const voice = useJarvis()
  const [open, setOpen] = React.useState(false)
  const usable = !!PinDialog && !!client

  React.useEffect(() => {
    if (!usable) return
    void refreshStatus(client)
    const timer = setInterval(() => void refreshStatus(client), STATUS_MS)
    return () => clearInterval(timer)
  }, [usable, client])

  // The microphone starts only for a tablet that can actually unlock. Once started it stays while the card
  // is there: a failed status request must not cut the connection that carries an approval.
  const ready = state.status.phase === 'ready' && state.status.data.configured && state.status.data.enabled
  const [wanted, setWanted] = React.useState(false)
  React.useEffect(() => {
    if (ready && usable && !readonly) setWanted(true)
  }, [ready, usable, readonly])
  React.useEffect(() => (wanted ? acquireJarvis() : undefined), [wanted])

  const lockedLeft = useTicking(() => (state.lockedUntil ? Math.max(0, Math.ceil((state.lockedUntil - Date.now()) / 1000)) : 0))
  const wasLocked = React.useRef(false)
  React.useEffect(() => {
    if (wasLocked.current && !lockedLeft && client) void refreshStatus(client)
    wasLocked.current = lockedLeft > 0
  }, [lockedLeft, client])

  const view = cardView({
    hasDialog: !!PinDialog,
    client,
    readonly,
    status: state.status,
    lockedUntil: state.lockedUntil,
    lockedAll: state.lockedAll,
    now: Date.now(),
    voice,
    link,
  })
  const hint = useHint(view, lockedLeft)
  const unlocked = view.kind === 'elevated'
  const mayEnter = view.kind === 'ready' || view.kind === 'lockout'
  React.useEffect(() => {
    if (!mayEnter) setOpen(false)
  }, [mayEnter])

  const leftover = state.status.phase === 'ready' && !unlocked && view.kind !== 'activating' ? state.status.data.active : null
  const time = (seconds: number) => new Date(seconds * 1000).toLocaleTimeString(lang, { hour: '2-digit', minute: '2-digit' })

  return (
    <section className={`ed-card ed-pin${skin === 'grid' ? ' lx-card' : ''}${unlocked ? ' ed-pin--open' : ''}`}>
      <div className="ed-pin__top">
        <div className="ed-pin__orb"><Icon name={unlocked ? 'lock_open' : 'lock'} size={22} /></div>
        <div className="ed-pin__head">
          <b className="ed-clip">{config.name || t('dash.pin.title')}</b>
          <span role="status">{hint}</span>
        </div>
      </div>

      {view.kind === 'elevated' && <Unlocked until={view.until} link={link} readonly={readonly} />}

      {view.kind === 'ready' && link.ended && <div className="ed-pin__note" role="status">{t(`dash.pin.ended.${link.ended}`)}</div>}
      {!unlocked && (leftover || state.unrevoked !== null) && (
        <div className="ed-pin__note">
          {state.unrevoked !== null ? (
            <p className="ed-pin__warn" role="alert">{t('dash.pin.unrevoked', { time: time(state.unrevoked) })}</p>
          ) : (
            leftover && t('dash.pin.leftover', { time: time(leftover.expires_at) })
          )}
          {leftover && (
            <button type="button" className="ed-tap ed-pin__btn" onClick={() => void revoke(leftover.approval_id, leftover.expires_at)}>
              {t('dash.pin.revoke')}
            </button>
          )}
        </div>
      )}

      {view.kind === 'ready' && (
        <button
          type="button"
          className="ed-tap ed-pin__btn ed-pin__btn--go ed-pin__unlock"
          onClick={() => {
            clearDialogError()
            setOpen(true)
          }}
        >
          <Icon name="lock_open" size={20} />
          {t('dash.pin.unlock')}
        </button>
      )}
      {view.kind === 'error' && client && (
        <button type="button" className="ed-tap ed-pin__btn" onClick={() => void refreshStatus(client)}>{t('dash.pin.retry')}</button>
      )}
      {view.kind === 'voice' && view.why === 'muted' && (
        <button type="button" className="ed-tap ed-pin__btn" onClick={() => setJarvisMuted(false)}>{t('jarvis.unmute')}</button>
      )}
      {view.kind === 'voice' && view.why === 'error' && voice.reason && JARVIS_MANUAL_REASONS.has(voice.reason) && (
        <button type="button" className="ed-tap ed-pin__btn" onClick={reconnectJarvis}>{t('jarvis.reconnect')}</button>
      )}
      {voice.needsTap && (view.kind === 'ready' || unlocked) && <div className="ed-pin__note">{t('jarvis.tap_audio')}</div>}

      {PinDialog && client && open && mayEnter && (
        <PinDialog
          title={t('dash.pin.dialog.title')}
          onSubmit={(pin) => {
            void submitPin(client, pin).then((sent) => {
              if (sent) setOpen(false)
            })
          }}
          onClose={() => setOpen(false)}
          error={state.dialogError ? t(`dash.pin.error.${state.dialogError}`) : null}
          lockedUntil={lockedLeft ? state.lockedUntil : null}
          busy={state.submitting}
          labels={{
            prompt: t('dash.pin.dialog.prompt'),
            entered: t('dash.pin.dialog.entered'),
            ok: t('dash.pin.dialog.ok'),
            delete: t('dash.pin.dialog.delete'),
            keypad: t('dash.pin.dialog.keypad'),
            locked: t('dash.pin.dialog.locked'),
          }}
        />
      )}
    </section>
  )
}

export const pin: CardDefinition = {
  component: Pin,
  schema: schema('pin'),
  chrome: false,
  ownTitle: true,
  grow: 0,
  size: () => ({ columns: 4, rows: 5 }),
}
