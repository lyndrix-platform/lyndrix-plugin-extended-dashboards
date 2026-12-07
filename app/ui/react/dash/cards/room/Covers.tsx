// The shutter panel: shutter picture, open / stop / close, one tab per cover.
import React from 'react'
import { Icon } from '../../icons'
import { isUnavailable, nameOf } from '../../format'
import { call, canDo, useBusy, useEntity, useLinkOpen } from '../../hostApi'
import { useWords } from '../../useWords'
import type { RoomItem } from './config'
import { coverView } from './devices'

const BUTTONS: [string, string, string][] = [
  ['open_cover', 'expand_less', 'cover.do_open'],
  ['stop_cover', 'stop', 'cover.do_stop'],
  ['close_cover', 'expand_more', 'cover.do_close'],
]

export function CoverPanel({ covers, readonly }: { covers: RoomItem[]; readonly: boolean }) {
  const { t } = useWords()
  const [selected, setSelected] = React.useState(covers[0].entity)
  const cover = covers.find((item) => item.entity === selected) ?? covers[0]
  const state = useEntity(cover.entity)
  const busy = useBusy(cover.entity)
  const linkOpen = useLinkOpen()
  const dead = isUnavailable(state)
  const { closedPct, status } = coverView(state, dead)
  const statusText = t(status.key, { pct: status.pct })
  const name = cover.name ?? nameOf(cover.entity, state)
  return (
    <div className="ed-roompanel ed-roomcover">
      <div className="ed-roompanel__title">
        <div className="ed-clip">
          <b>{t('cover.title')}</b>
          <span className="ed-num ed-live ed-clip">{covers.length > 1 ? `${name} · ${statusText}` : statusText}</span>
        </div>
        <Icon name="blinds" size={26} />
      </div>
      {covers.length > 1 && (
        <div className="ed-roomwins" role="tablist">
          {covers.map((item) => (
            <button
              key={item.entity}
              type="button"
              role="tab"
              aria-selected={item.entity === cover.entity}
              className={`ed-roomseg__b${item.entity === cover.entity ? ' is-on' : ''}`}
              onClick={() => setSelected(item.entity)}
            >
              {item.name ?? nameOf(item.entity, undefined)}
            </button>
          ))}
        </div>
      )}
      <div className={`ed-roomcover__body ed-live${busy ? ' ed-busy' : ''}`}>
        <div className="ed-roomshutter" role="img" aria-label={`${name}: ${statusText}`}>
          <div className="ed-roomshutter__slats" style={{ transform: `scaleY(${dead ? 0 : closedPct / 100})` }} />
        </div>
        <div className="ed-roomcbtn">
          {BUTTONS.map(([action, icon, label]) => (
            <button
              key={action}
              type="button"
              aria-label={t(label, { name })}
              disabled={readonly || !linkOpen || dead || !canDo(cover.entity, action)}
              onClick={() => void call(cover.entity, action)}
            >
              <Icon name={icon} size={22} />
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}
