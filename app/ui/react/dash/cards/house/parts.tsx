// Pieces the house cards share: the tile frame, the three cover buttons, the title of a strip card.
import React from 'react'
import { useDashboardContext } from '../../context'
import { call, canDo, Icon, useLinkOpen } from '../../hostApi'
import { useWords } from '../../useWords'

/** Class list of a tile: its own surface, an `lx-card` in the shell's grid skin. */
export function useTileClass(extra: string): string {
  const { skin } = useDashboardContext()
  return `ed-htile${skin === 'grid' ? ' lx-card' : ''} ${extra}`
}

export const COVER_BUTTONS: readonly [action: string, icon: string, label: string][] = [
  ['open_cover', 'expand_less', 'cover.do_open'],
  ['stop_cover', 'stop', 'cover.do_stop'],
  ['close_cover', 'expand_more', 'cover.do_close'],
]

/** Open, stop, close for one cover entity. `name` is what the screen reader hears ("Alle Rollläden hochfahren"). */
export function CoverButtons({ entity, name, down, className }: { entity: string; name: string; down: boolean; className: string }) {
  const { t } = useWords()
  const linkOpen = useLinkOpen()
  return (
    <>
      {COVER_BUTTONS.map(([action, icon, label]) => (
        <button
          key={action}
          type="button"
          className={className}
          aria-label={t(label, { name })}
          disabled={down || !linkOpen || !canDo(entity, action)}
          onClick={() => void call(entity, action)}
        >
          <Icon name={icon} size={20} />
        </button>
      ))}
    </>
  )
}

/** Icon and title of a strip card (energy, devices, vacuum, media). */
export function CardHead({ icon, title, children }: { icon: string; title: string; children?: React.ReactNode }) {
  return (
    <h3 className="ed-hhead">
      <Icon name={icon} size={18} />
      <span className="ed-clip">{title}</span>
      {children}
    </h3>
  )
}
