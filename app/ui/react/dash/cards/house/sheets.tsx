// The popups of the house cards: covers of all rooms, scenes of all rooms,
// the guests' QR codes and the "everybody out" dialog.
import React from 'react'
import type { DashboardApi } from '../../contract'
import type { LinkState } from '../../types'
import { toastError } from '../../actions'
import { DashApiError, dashApi } from '../../api'
import { streamNoteKey } from '../../errors'
import { isUnavailable, nameOf } from '../../format'
import { call, canDo, closeSheet, Icon, openSheet, query, toast, useBusy, useEntity } from '../../hostApi'
import { useOpeningsCheck, useSafety } from '../../features/safety'
import { entityStore, useLink } from '../../store'
import { Section, Sheet } from '../../ui/Sheet'
import { useDialog } from '../../ui/useDialog'
import { useWords } from '../../useWords'
import {
  awayOpeningsOf, awayOutcome, awayWarnings, awayStepLabel, awayStepsOf, coverStatus, groupByRoom, guestsOf, type AwayOpening, type AwayStepResult,
  type Ref,
} from './logic'
import { CoverButtons } from './parts'

// ─── Covers ──────────────────────────────────────────────────────────────────

function CoverCard({ cover }: { cover: Ref }) {
  const { t } = useWords()
  const state = useEntity(cover.entity)
  const busy = useBusy(cover.entity)
  const down = isUnavailable(state)
  const status = coverStatus(state)
  const name = cover.name ?? nameOf(cover.entity, state)
  return (
    <div className={`ed-covers__cv ed-live${down ? ' is-down' : ''}${busy ? ' ed-busy' : ''}`}>
      <div className="ed-covers__top">
        <div className="ed-shutter" aria-hidden="true">
          <div className="ed-shutter__slats" style={{ transform: `scaleY(${status.closed / 100})` }} />
        </div>
        <div className="ed-covers__txt">
          <b className="ed-clip">{name}</b>
          <span className="ed-num ed-clip">{t(status.key, status.params)}</span>
        </div>
      </div>
      <div className="ed-covers__btns">
        <CoverButtons entity={cover.entity} name={name} down={down} className="ed-hbtn ed-hpress" />
      </div>
    </div>
  )
}

function CoversSheet({ all, dashboard }: { all: string | null; dashboard: DashboardApi }) {
  const { t } = useWords()
  // Hidden rooms count: a room tile that is not on the page still has shutters.
  const groups = groupByRoom(dashboard.cards('room'), 'covers')
  // The group of "all shutters" buttons sits in the title row; on a narrow screen it would squeeze the title out, so a copy opens the body instead (CSS shows one of them).
  const allButtons = (where: 'head' | 'body') =>
    all ? (
      <div className={`ed-covers__all ed-covers__all--${where}`} role="group" aria-label={t('cover.all')}>
        <span>{t('cover.all')}</span>
        <CoverButtons entity={all} name={t('cover.all')} down={false} className="ed-hbtn ed-hbtn--chip ed-hpress" />
      </div>
    ) : null
  return (
    <Sheet title={t('cover.title')} icon="blinds" head={allButtons('head')}>
      {allButtons('body')}
      {groups.length ? (
        groups.map((group) => (
          <Section key={group.id} title={group.name} icon={group.icon}>
            <div className="ed-covers__grid">{group.items.map((cover) => <CoverCard key={cover.entity} cover={cover} />)}</div>
          </Section>
        ))
      ) : (
        <div className="ed-hempty">{t('cover.none')}</div>
      )}
    </Sheet>
  )
}

export const openCovers = (all: string | null, dashboard: DashboardApi): void =>
  openSheet(() => <CoversSheet all={all} dashboard={dashboard} />)

// ─── Scenes ──────────────────────────────────────────────────────────────────

function SceneChip({ scene, active }: { scene: Ref; active: boolean }) {
  const busy = useBusy(scene.entity)
  return (
    <button
      type="button"
      className={`ed-scenes__sc ed-hpress${active ? ' is-on' : ''}${busy ? ' ed-busy' : ''}`}
      aria-pressed={active}
      disabled={!canDo(scene.entity, 'turn_on')}
      onClick={() => void call(scene.entity, 'turn_on')}
    >
      <Icon name={scene.icon ?? 'light_mode'} size={20} />
      <SceneName scene={scene} />
    </button>
  )
}

function SceneName({ scene }: { scene: Ref }) {
  const state = useEntity(scene.entity)
  return <span className="ed-clip">{scene.name ?? nameOf(scene.entity, state)}</span>
}

function ScenesSheet({ dashboard }: { dashboard: DashboardApi }) {
  const { t } = useWords()
  const groups = groupByRoom(dashboard.cards('room'), 'scenes')
  // A scene has no state of its own: the one belonging to the current house mode is highlighted.
  const modeEntity = dashboard.cards('mode-select').map((card) => card.entity).find((entity): entity is string => typeof entity === 'string')
  const mode = useEntity(modeEntity)
  const current = isUnavailable(mode) ? null : mode!.s
  return (
    <Sheet title={t('scenes.title')} icon="auto_mode">
      <div className="ed-scenes">
        {groups.map((group) => (
          <Section key={group.id} title={group.name} icon={group.icon}>
            <div className="ed-scenes__grid">
              {group.items.map((scene) => <SceneChip key={scene.entity} scene={scene} active={!!scene.mode && scene.mode === current} />)}
            </div>
          </Section>
        ))}
      </div>
    </Sheet>
  )
}

export const openScenes = (dashboard: DashboardApi): void => openSheet(() => <ScenesSheet dashboard={dashboard} />)

// ─── Guests ──────────────────────────────────────────────────────────────────

function QrCard({ entity, title, icon }: { entity: string; title: string; icon: string }) {
  const { t } = useWords()
  const [url, setUrl] = React.useState<string | null>(null)
  const [failed, setFailed] = React.useState(false)
  React.useEffect(() => {
    let alive = true
    let made: string | null = null
    setUrl(null)
    setFailed(false)
    query('image', { entity_id: entity }).then(
      (blob) => {
        made = URL.createObjectURL(blob)
        if (alive) setUrl(made)
        else URL.revokeObjectURL(made)
      },
      () => alive && setFailed(true),
    )
    return () => {
      alive = false
      if (made) URL.revokeObjectURL(made)
    }
  }, [entity])
  return (
    <figure className="ed-guests__qr">
      <div className="ed-guests__img">
        {url ? <img src={url} alt={t('guests.qr_alt', { name: title })} /> : <span>{t(failed ? 'guests.failed' : 'common.loading')}</span>}
      </div>
      <figcaption><Icon name={icon} size={18} />{title}</figcaption>
    </figure>
  )
}

function GuestsSheet({ dashboard }: { dashboard: DashboardApi }) {
  const { t } = useWords()
  const guests = guestsOf(dashboard.features.guests)
  if (!guests) return null
  return (
    <Sheet title={t('guests.title')} icon="groups" size="mid">
      <div className="ed-guests__qrs">
        {guests.wifi && <QrCard entity={guests.wifi} title={t('guests.wifi')} icon="wifi" />}
        {guests.pairdrop && <QrCard entity={guests.pairdrop} title={t('guests.pairdrop')} icon="share" />}
      </div>
      <p className="ed-guests__note">{guests.text ?? t('guests.hint')}</p>
    </Sheet>
  )
}

export const openGuests = (dashboard: DashboardApi): void => openSheet(() => <GuestsSheet dashboard={dashboard} />)

// ─── Everybody out ───────────────────────────────────────────────────────────

/** `features.away.check_openings` (default true). */
const awayChecksOpenings = (away: unknown): boolean =>
  !(typeof away === 'object' && away !== null && (away as { check_openings?: unknown }).check_openings === false)

/** Why the windows cannot be checked while the live connection is not up (a sentence, already translated). */
function whyUnchecked(link: LinkState, t: (key: string) => string): string {
  if (link.phase === 'unavailable') return `${t('dash.stream.lead')} ${t(streamNoteKey(link.code))}`
  return t(link.phase === 'retrying' ? 'away.reason_retrying' : 'away.reason_connecting')
}

function AwayDialog({ dashboard }: { dashboard: DashboardApi }) {
  const { t } = useWords()
  const dialog = React.useRef<HTMLDivElement>(null)
  useDialog(dialog, closeSheet)
  const steps = awayStepsOf(dashboard.features.away)
  // The check is live: it follows states that arrive while the dialog is open. The dialog has a fixed height with
  // its own scrolling body and the buttons below it, so a list growing or shrinking never moves the buttons.
  const safety = useSafety(dashboard.features)
  const check = useOpeningsCheck(dashboard.features)
  const link = useLink()
  const live = link.phase === 'open'
  const checking = awayChecksOpenings(dashboard.features.away) && (safety?.openings.length ?? 0) > 0
  const nameFor = (id: string) => safety?.openings.find((o) => o.entity === id)?.name ?? nameOf(id, entityStore.get(id))
  // The server's own list (its 409 answer) replaces ours once it came: it saw the states at the moment of the call.
  const [server, setServer] = React.useState<AwayOpening[] | null>(null)
  const warnings = awayWarnings({ checking, live, check, server, nameFor })
  const openNames = warnings.open
  const unknownNames = warnings.unknown
  const unchecked = warnings.unchecked ? whyUnchecked(link, t) : null
  const [running, setRunning] = React.useState(false)
  const [results, setResults] = React.useState<AwayStepResult[] | null>(null)

  const go = () => {
    setRunning(true)
    dashApi.away(dashboard.id, server !== null).then(
      (result) => {
        const outcome = awayOutcome(result)
        if (outcome.ok) {
          closeSheet()
          toast(t('away.done'), 'ok')
        } else {
          // Stay open: the person needs to see which step did not run.
          setResults(result.steps)
          setRunning(false)
          toast(t('away.partly', { count: outcome.failed.length }), 'error')
        }
      },
      (err) => {
        setRunning(false)
        if (err instanceof DashApiError && err.code === 'confirmation_required' && server === null) {
          // A backend that checks windows wants a yes to what it found; nothing ran yet.
          setServer(awayOpeningsOf(err.body?.openings))
          return
        }
        toastError(err)
      },
    )
  }

  return (
    <div className="ed-layer" data-ed-layer>
      <div className="ed-scrim" onClick={closeSheet} />
      <div ref={dialog} className="ed-dialog ed-away" role="alertdialog" aria-modal="true" aria-labelledby="ed-away-title" tabIndex={-1}>
        <h3 id="ed-away-title">{t('away.title')}</h3>
        <div className="ed-away__body">
          {!results && unchecked && (
            <div className="ed-away__warn" role="status">
              <Icon name="warning" size={20} />
              <span><b>{t('away.unchecked')}</b> {unchecked} {t('away.unchecked_hint')}</span>
            </div>
          )}
          {!results && openNames.length > 0 && (
            <div className="ed-away__warn" role="status">
              <Icon name="warning" size={20} />
              <span>{t('away.open', { names: openNames.join(', '), count: openNames.length })}</span>
            </div>
          )}
          {!results && unknownNames.length > 0 && (
            <div className="ed-away__warn" role="status">
              <Icon name="help" size={20} />
              <span>{t('away.unknown', { names: unknownNames.join(', '), count: unknownNames.length })}</span>
            </div>
          )}
          {!results && server && !openNames.length && !unknownNames.length && (
            <div className="ed-away__warn" role="status">
              <Icon name="warning" size={20} />
              <span>{t('away.server_confirm')}</span>
            </div>
          )}
          <p>{results ? t('away.partly', { count: results.filter((step) => !step.ok).length }) : t('away.body')}</p>
          <ul className={`ed-away__steps${results ? ' is-result' : ''}`}>
            {(results ?? steps).map((step) => {
              const done = results && 'ok' in step ? step.ok : null
              return (
                <li key={`${step.entity}-${step.action}`} className={done === null ? '' : done ? 'is-ok' : 'is-failed'}>
                  <span className="ed-clip">{awayStepLabel(step)}</span>
                  {done !== null && (
                    <span className="ed-away__res">
                      <Icon name={done ? 'check_circle' : 'error'} size={16} />
                      {t(done ? 'dash.house.away.step_ok' : 'dash.house.away.step_failed')}
                    </span>
                  )}
                </li>
              )
            })}
          </ul>
        </div>
        <div className="ed-dialog__row">
          <button type="button" className="lx-btn lx-btn--secondary ed-btn" onClick={closeSheet}>
            {t(results ? 'dash.common.close' : 'confirm.no')}
          </button>
          {!results && (
            <button type="button" className="lx-btn lx-btn--primary ed-btn" data-autofocus disabled={running} onClick={go}>
              {t(running ? 'away.running' : server ? 'away.go_anyway' : 'away.go')}
            </button>
          )}
        </div>
      </div>
    </div>
  )
}

export const openAway = (dashboard: DashboardApi): void => openSheet(() => <AwayDialog dashboard={dashboard} />)
