// The room's speaker: what plays, previous / play-pause / next.
import React from 'react'
import { Icon } from '../../icons'
import { isUnavailable } from '../../format'
import { call, canDo, useBusy, useEntity, useLinkOpen } from '../../hostApi'
import { useWords } from '../../useWords'

export function Media({ entity, readonly }: { entity: string; readonly: boolean }) {
  const { t } = useWords()
  const state = useEntity(entity)
  const busy = useBusy(entity)
  const linkOpen = useLinkOpen()
  const dead = isUnavailable(state)
  const playing = state?.s === 'playing'
  const title = typeof state?.a.media_title === 'string' ? state.a.media_title : null
  const artist = typeof state?.a.media_artist === 'string' ? state.a.media_artist : null
  const line = dead ? t('state.unavailable') : [artist, title].filter(Boolean).join(' · ') || t(playing ? 'media.playing' : 'media.idle')
  const buttons: [string, string, string][] = [
    ['media_previous_track', 'skip_previous', 'media.previous'],
    [playing ? 'media_pause' : 'media_play', playing ? 'pause' : 'play_arrow', playing ? 'media.pause' : 'media.play'],
    ['media_next_track', 'skip_next', 'media.next'],
  ]
  return (
    <div className={`ed-roomrow ed-live${busy ? ' ed-busy' : ''}`}>
      <div className="ed-roomrow__art"><Icon name="speaker" size={24} /></div>
      <div className="ed-roomrow__txt ed-clip">
        <b>{t('media.title')}</b>
        <span className="ed-roomrow__sub ed-clip">{line}</span>
      </div>
      {buttons.map(([action, icon, label]) => (
        <button
          key={label}
          type="button"
          className="ed-roombtn"
          aria-label={t(label)}
          disabled={readonly || !linkOpen || dead || !canDo(entity, action)}
          onClick={() => void call(entity, action)}
        >
          <Icon name={icon} size={20} />
        </button>
      ))}
    </div>
  )
}
