// `quick` — buttons for what the dashboard has: the scenes of the rooms, the
// media popup, the guests' QR codes and "everybody out".
//
// The `away` and `guests` features need no UI outside a sheet, so they are not
// registered in features/index.ts: this card reads `dashboard.features`.
import React from 'react'
import type { CardDefinition, CardProps } from '../contract'
import { Icon } from '../hostApi'
import { useWords } from '../useWords'
import { groupByRoom } from './house/logic'
import { useTileClass } from './house/parts'
import { openAway, openGuests, openScenes } from './house/sheets'
import { openMedia } from './media'
import schema from './schemas'

interface Item { key: string; icon: string; label: string; away?: boolean; open: () => void }

function Quick({ dashboard }: CardProps) {
  const { t } = useWords()
  const items: Item[] = []
  if (groupByRoom(dashboard.cards('room'), 'scenes').length) {
    items.push({ key: 'scenes', icon: 'auto_mode', label: 'scenes.title', open: () => openScenes(dashboard) })
  }
  const media = dashboard.cards('media')[0]
  if (media) items.push({ key: 'media', icon: 'music_note', label: 'media.panel', open: () => openMedia(media) })
  if (dashboard.features.guests) items.push({ key: 'guests', icon: 'qr_code', label: 'guests.title', open: () => openGuests(dashboard) })
  // A caller who may not run features never sees the away button (the host refuses it anyway).
  if (dashboard.features.away && dashboard.featureControl) {
    items.push({ key: 'away', icon: 'logout', label: 'away.button', away: true, open: () => openAway(dashboard) })
  }
  const className = useTileClass(`ed-quick ed-quick--${items.length}`)
  // Nothing to offer: no empty box
  if (!items.length) return null
  return (
    <div className={className} role="group" aria-label={t('dash.house.quick.title')}>
      {items.map((item) => (
        <button key={item.key} type="button" className={`ed-quick__b ed-hpress${item.away ? ' ed-quick__b--away' : ''}`} onClick={item.open}>
          <Icon name={item.icon} size={22} />
          <span className="ed-clip">{t(item.label)}</span>
        </button>
      ))}
    </div>
  )
}

export const quick: CardDefinition = {
  component: Quick,
  schema: schema('quick'),
  chrome: false,
  ownTitle: true,
  size: () => ({ columns: 3, rows: 2 }),
}
