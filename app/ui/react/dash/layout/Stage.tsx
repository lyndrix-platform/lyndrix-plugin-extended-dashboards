// The `stage` layout: a fixed stage of `layout.width × layout.height` (1280 ×
// 800 by default) scaled as a whole, like the old wall. A header strip on top
// (72 px; in fullscreen always, carrying the page's `tools` at its right end), a side column (376 px) when the view has side cards, and the cards
// as 12 columns whose rows share the remaining height equally. No scrolling.
// Under 760 px wide it falls back to the grid layout.
import React from 'react'
import { CardHost } from '../CardHost'
import { Overlays } from '../ui/Overlays'
import type { LayoutDoc, ViewDoc } from '../types'
import { Aura } from './Aura'
import { CardCell, useCells, useStack } from './Cells'
import { GridLayout } from './Grid'
import { useStage } from './useStage'
import { useStripFit } from './useStripFit'

export const STAGE_DEFAULT = { width: 1280, height: 800 }

export function StageLayout({ view, layout, full, tools }: { view: ViewDoc; layout: LayoutDoc; full: boolean; tools?: React.ReactNode }) {
  const host = React.useRef<HTMLDivElement>(null)
  const box = useStage(host, layout.width ?? STAGE_DEFAULT.width, layout.height ?? STAGE_DEFAULT.height, full)
  const { cells, rows } = useCells(view.cards)
  const header = useStack(view.header)
  const side = useStack(view.side)
  const strip = useStripFit(`${view.id}|${header.length}|${!!tools}|${box.compact}`)

  return (
    <div ref={host} className={`ed-stagehost${box.compact ? ' ed-stagehost--compact' : ''}`} style={box.compact ? undefined : { height: box.hostHeight }}>
      {box.compact ? (
        <>
          {tools && <div className="ed-toolbar" data-ed-page><h2 className="ed-clip">{view.title}</h2><div className="ed-tools">{tools}</div></div>}
          <GridLayout view={view} />
        </>
      ) : (
        <div className="ed-stage" style={{ width: box.width, height: box.height, transform: `scale(${box.scale})` }}>
          {/* Background slot: behind the page (header, cards, side), above the stage's base colour. */}
          <div className="ed-stage__bg" aria-hidden="true"><Aura /></div>
          <div className={`ed-page ed-page--stage${header.length || tools ? ' ed-page--strip' : ''}`} data-ed-page>
            {(header.length > 0 || tools) && (
              <div ref={strip} className="ed-strip">
                {header.length === 0 && <h2 className="ed-strip__title ed-clip">{view.title}</h2>}
                {header.map(({ card }, i) => (
                  <div key={card.id} className={i === 0 ? 'ed-header__first' : 'ed-header__rest'}><CardHost config={card} /></div>
                ))}
                {tools && <div className="ed-tools">{tools}</div>}
              </div>
            )}
            <div className={`ed-body${side.length ? ' ed-body--side' : ''}`}>
              <div className="ed-cards" style={{ gridTemplateRows: `repeat(${Math.max(rows, 1)}, minmax(0, 1fr))` }}>
                {cells.map((cell) => <CardCell key={cell.card.id} {...cell} />)}
              </div>
              {side.length > 0 && (
                <aside className="ed-side">
                  {side.map(({ card, grow }) => (
                    <div key={card.id} className="ed-cell ed-cell--stack" style={{ flex: grow > 0 ? `${grow} 1 0` : '0 0 auto' }}><CardHost config={card} /></div>
                  ))}
                </aside>
              )}
            </div>
          </div>
          <Overlays features />
        </div>
      )}
    </div>
  )
}
