// Placing cards on the 12-column grid. Pure.
//
// Cards with `at` are fixed where they say. The others flow in reading order
// (left to right, top to bottom) into the first free spot at or after the
// previous flowing card, around the fixed ones. A card never moves ahead of the
// one before it, so the order in the file is the order on the screen.
import type { At, CardConfig } from '../types'

export const COLUMNS = 12
export const DEFAULT_SIZE = { columns: 3, rows: 2 }

export interface Rect { column: number; row: number; columns: number; rows: number }
export interface PlaceInput {
  /** fixed position (1-based), from the card's `at` */
  at?: At
  /** default size from the card definition; falls back to 3 × 2 */
  size?: { columns: number; rows: number }
}
export interface Placed { rects: Rect[]; rows: number }

const clamp = (value: number, min: number, max: number) => Math.min(Math.max(Math.trunc(value), min), max)

/**
 * The order cards are shown in. Today: file order without `hidden` cards.
 * `order` (card ids, a tablet's own sequence) will put named cards first, in
 * that order, and may bring `hidden` cards back by naming them; the rest keep
 * file order.
 */
export function arrange<T extends Pick<CardConfig, 'id' | 'hidden'>>(cards: readonly T[], order?: readonly string[]): T[] {
  if (!order?.length) return cards.filter((card) => !card.hidden)
  const byId = new Map(cards.map((card) => [card.id, card]))
  const named = order.map((id) => byId.get(id)).filter((card): card is T => !!card)
  const rest = cards.filter((card) => !card.hidden && !order.includes(card.id))
  return [...new Set([...named, ...rest])]
}

/** Resolve a card's footprint: its `at`, else the definition's default size. */
export function footprint(input: PlaceInput): { columns: number; rows: number } {
  const size = input.size ?? DEFAULT_SIZE
  return { columns: clamp(size.columns, 1, COLUMNS), rows: clamp(size.rows, 1, 100) }
}

export function place(cards: readonly PlaceInput[]): Placed {
  const taken: boolean[][] = [] // taken[row][column], 1-based
  const mark = (rect: Rect) => {
    for (let r = rect.row; r < rect.row + rect.rows; r++) {
      const line = (taken[r] ??= [])
      for (let c = rect.column; c < rect.column + rect.columns; c++) line[c] = true
    }
  }
  const free = (rect: Rect) => {
    for (let r = rect.row; r < rect.row + rect.rows; r++) {
      const line = taken[r]
      if (!line) continue
      for (let c = rect.column; c < rect.column + rect.columns; c++) if (line[c]) return false
    }
    return true
  }

  const rects: (Rect | null)[] = cards.map((card) => {
    if (!card.at) return null
    const columns = clamp(card.at.columns, 1, COLUMNS)
    const column = clamp(card.at.column, 1, COLUMNS - columns + 1)
    return { column, row: clamp(card.at.row, 1, 1000), columns, rows: clamp(card.at.rows, 1, 100) }
  })
  for (const rect of rects) if (rect) mark(rect)

  let cursorRow = 1
  let cursorColumn = 1
  const out = rects.map((fixed, index) => {
    if (fixed) return fixed
    const { columns, rows } = footprint(cards[index])
    for (let row = cursorRow; ; row++) {
      for (let column = row === cursorRow ? cursorColumn : 1; column <= COLUMNS - columns + 1; column++) {
        const rect = { column, row, columns, rows }
        if (free(rect)) {
          mark(rect)
          cursorRow = row
          cursorColumn = column + columns
          return rect
        }
      }
    }
  })
  return { rects: out, rows: out.reduce((max, r) => Math.max(max, r.row + r.rows - 1), 0) }
}
