// The `grid` layout: a page that scrolls. A header row above, 12 columns of
// cards (row height 56 px, gap 12 px), a 320 px side column from 1100 px of
// width (below the cards under that), one column below 700 px. It sits on the
// shell's content area and paints no background of its own. All the width
// rules are container queries on `.ed-page`, because the page is narrower
// than the window when the shell shows its sidebar.
import React from 'react'
import { Overlays } from '../ui/Overlays'
import type { ViewDoc } from '../types'
import { CardCell, cellStyle, useCells, useStack } from './Cells'
import { CardHost } from '../CardHost'

export function GridLayout({ view }: { view: ViewDoc }) {
  const { cells } = useCells(view.cards)
  const header = useStack(view.header)
  const side = useStack(view.side)
  return (
    <>
      <div className="ed-page ed-page--grid" data-ed-page>
        {header.length > 0 && (
          <div className="ed-header">
            {header.map(({ card }, i) => (
              <div key={card.id} className={i === 0 ? 'ed-header__first' : 'ed-header__rest'}><CardHost config={card} /></div>
            ))}
          </div>
        )}
        <div className={`ed-body${side.length ? ' ed-body--side' : ''}`}>
          <div className="ed-cards">{cells.map((cell) => <CardCell key={cell.card.id} {...cell} />)}</div>
          {side.length > 0 && (
            <aside className="ed-side">
              {side.map(({ card, rows }) => (
                <div key={card.id} className="ed-cell ed-cell--stack" style={cellStyle({ column: 1, columns: 1, row: 1, rows })}><CardHost config={card} /></div>
              ))}
            </aside>
          )}
        </div>
      </div>
      <Overlays features />
    </>
  )
}
