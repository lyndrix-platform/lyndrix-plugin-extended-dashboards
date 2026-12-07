// `media` — now playing and transport controls for a list of players.
// `openMedia(config)` opens the same list in a popup (the `quick` card does,
// when the card itself is `hidden`).
import React from 'react'
import type { CardDefinition, CardProps } from '../contract'
import type { CardConfig } from '../types'
import { isUnavailable, nameOf } from '../format'
import { call, canDo, Icon, openSheet, useBusy, useEntity, useLinkOpen } from '../hostApi'
import { Sheet } from '../ui/Sheet'
import { useWords } from '../useWords'
import { playerLine, refsOf, steppedVolume, VOLUME_STEP, type Ref } from './house/logic'
import { CardHead } from './house/parts'
import schema, { attributesOf } from './schemas'

const TRANSPORT: readonly [action: string, icon: string, label: string][] = [
  ['media_previous_track', 'skip_previous', 'media.previous'],
  ['media_play', 'play_arrow', 'media.play'],
  ['media_next_track', 'skip_next', 'media.next'],
  ['media_stop', 'stop', 'media.stop'],
]

function PlayerCard({ player }: { player: Ref }) {
  const { t } = useWords()
  const state = useEntity(player.entity)
  const busy = useBusy(player.entity)
  const linkOpen = useLinkOpen()
  const down = isUnavailable(state)
  const off = state?.s === 'off' || state?.s === 'standby'
  const playing = state?.s === 'playing'
  const line = playerLine(state)
  const volume = typeof state?.a.volume_level === 'number' ? state.a.volume_level : null
  const name = player.name ?? nameOf(player.entity, state)
  const can = (action: string) => !down && canDo(player.entity, action)
  // A volume step is computed from the shown level: with the stream down that level may be stale and no new one arrives.
  const canStep = can('volume_set') && linkOpen
  const setVolume = (delta: number) => {
    if (volume !== null) void call(player.entity, 'volume_set', { volume_level: steppedVolume(volume, delta) })
  }
  return (
    <div className={`ed-media__pl ed-live${playing ? ' is-on' : ''}${down || off ? ' is-off' : ''}${busy ? ' ed-busy' : ''}`}>
      <div className="ed-media__top">
        <span className="ed-media__ic"><Icon name={player.icon ?? (playing ? 'music_note' : 'speaker')} size={22} /></span>
        <div className="ed-media__txt">
          <b className="ed-clip">{name}</b>
          <span className="ed-clip">{'key' in line ? t(line.key) : line.text}</span>
        </div>
        {(canDo(player.entity, 'turn_on') || canDo(player.entity, 'turn_off')) && (
          <button
            type="button"
            className={`ed-hbtn ed-hbtn--box ed-hpress${off ? '' : ' is-on'}`}
            aria-label={t(off ? 'media.turn_on' : 'media.turn_off', { name })}
            aria-pressed={!off}
            disabled={!can(off ? 'turn_on' : 'turn_off')}
            onClick={() => void call(player.entity, off ? 'turn_on' : 'turn_off')}
          >
            <Icon name="power" size={18} />
          </button>
        )}
      </div>
      <div className="ed-media__ctl">
        {TRANSPORT.map(([action, icon, label]) => {
          // play and pause share a position: the button says what a tap does now
          const toggle = action === 'media_play'
          const act = toggle && playing ? 'media_pause' : action
          return (
            <button
              key={action}
              type="button"
              className="ed-hbtn ed-hpress"
              aria-label={t(toggle && playing ? 'media.pause' : label)}
              disabled={off || !can(act)}
              onClick={() => void call(player.entity, act)}
            >
              <Icon name={toggle && playing ? 'pause' : icon} size={20} />
            </button>
          )
        })}
        <span className="ed-media__vol" role="group" aria-label={t('media.volume')}>
          <button type="button" className="ed-hbtn ed-hpress" aria-label={t('media.quieter')} disabled={volume === null || !canStep} onClick={() => setVolume(-VOLUME_STEP)}>
            <Icon name="remove" size={18} />
          </button>
          <b className="ed-num">{volume === null ? '–' : Math.round(volume * 100)}</b>
          <button type="button" className="ed-hbtn ed-hpress" aria-label={t('media.louder')} disabled={volume === null || !canStep} onClick={() => setVolume(VOLUME_STEP)}>
            <Icon name="add" size={18} />
          </button>
        </span>
      </div>
    </div>
  )
}

function Media({ config }: CardProps) {
  const { t } = useWords()
  return (
    <div className="ed-media">
      <CardHead icon="speaker" title={String(config.name ?? t('media.title'))} />
      <div className="ed-media__list">{refsOf(config.players).map((player) => <PlayerCard key={player.entity} player={player} />)}</div>
    </div>
  )
}

function MediaSheet({ config }: { config: CardConfig }) {
  const { t } = useWords()
  return (
    <Sheet title={t('media.panel')} icon="music_note">
      <div className="ed-media__grid">{refsOf(config.players).map((player) => <PlayerCard key={player.entity} player={player} />)}</div>
    </Sheet>
  )
}

/** The players of a `media` card in a popup. */
export const openMedia = (config: CardConfig): void => openSheet(() => <MediaSheet config={config} />)

export const media: CardDefinition = {
  component: Media,
  schema: schema('media'),
  attributes: attributesOf('media'),
  ownTitle: true,
  size: () => ({ columns: 4, rows: 3 }),
}
