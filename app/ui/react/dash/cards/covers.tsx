// `covers` — all shutters at once as a tile; a tap on the tile opens the
// popup with the shutters of every room.
import React from 'react'
import type { CardDefinition, CardProps } from '../contract'
import { isUnavailable } from '../format'
import { Icon, useBusy, useEntity } from '../hostApi'
import { useWords } from '../useWords'
import { coverStatus } from './house/logic'
import { CoverButtons, useTileClass } from './house/parts'
import { openCovers } from './house/sheets'
import schema, { attributesOf } from './schemas'

function Covers({ config, dashboard, readonly }: CardProps) {
  const { t } = useWords()
  const entity = String(config.entity)
  const state = useEntity(entity)
  const busy = useBusy(entity)
  const down = isUnavailable(state)
  const status = coverStatus(state)
  const className = useTileClass(`ed-covers${down ? ' is-down' : ''}`)
  const title = String(config.name ?? t('tile.covers'))
  return (
    <div className={className}>
      <button type="button" className="ed-htile__open" onClick={() => openCovers(entity, dashboard)} aria-label={t('cover.show_all')} />
      <div className={`ed-htile__ic ed-live${busy ? ' ed-busy' : ''}`}>
        <Icon name={down ? 'error' : 'blinds'} size={24} />
      </div>
      <h3 className="ed-htile__name ed-clip">{title}</h3>
      <div className="ed-htile__st ed-clip ed-num ed-live">{t(status.key, status.params)}</div>
      <div className="ed-htile__actions">
        <CoverButtons entity={entity} name={title} down={down} className="ed-hbtn ed-hbtn--chip ed-hpress" />
      </div>
      {readonly && <span className="ed-hsr">{t('tile.readonly')}</span>}
    </div>
  )
}

export const covers: CardDefinition = {
  component: Covers,
  schema: schema('covers'),
  attributes: attributesOf('covers'),
  chrome: false,
  ownTitle: true,
  size: () => ({ columns: 3, rows: 2 }),
}
