// Shared by both layouts: ordering, sizing and placing the cards of a view.
import React from 'react'
import { CardHost } from '../CardHost'
import { usePacksRevision } from '../packLoader'
import { getCard } from '../registry'
import type { CardConfig, ViewDoc } from '../types'
import { arrange, footprint, place } from './place'
import type { Rect } from './place'

export interface Cell { card: CardConfig; rect: Rect }

const sizeOf = (card: CardConfig) => {
  const size = getCard(card.type)?.size
  return size ? size(card) : undefined
}

/** Ordered, hidden ones left out, and placed on the 12-column grid. */
export function useCells(cards: readonly CardConfig[]): { cells: Cell[]; rows: number } {
  // A package's cards get their size when its bundle has arrived.
  const packs = usePacksRevision()
  return React.useMemo(() => {
    const ordered = arrange(cards)
    const placed = place(ordered.map((card) => ({ at: card.at, size: sizeOf(card) })))
    return { cells: ordered.map((card, i) => ({ card, rect: placed.rects[i] })), rows: placed.rows }
  }, [cards, packs])
}

/** Cards that stack (header, side): ordered, with the rows they would take, for a minimum height. */
export function useStack(cards: readonly CardConfig[]): { card: CardConfig; rows: number; grow: number }[] {
  const packs = usePacksRevision()
  return React.useMemo(
    () => arrange(cards).map((card) => ({ card, rows: footprint({ size: sizeOf(card) }).rows, grow: getCard(card.type)?.grow ?? 1 })),
    [cards, packs],
  )
}

export const cellStyle = (rect: Rect): React.CSSProperties =>
  ({ '--c': rect.column, '--cs': rect.columns, '--r': rect.row, '--rs': rect.rows }) as React.CSSProperties

export function CardCell({ card, rect }: Cell) {
  return (
    <div className="ed-cell" style={cellStyle(rect)}>
      <CardHost config={card} />
    </div>
  )
}

export const regionsOf = (view: ViewDoc) => ({ header: view.header, cards: view.cards, side: view.side })
