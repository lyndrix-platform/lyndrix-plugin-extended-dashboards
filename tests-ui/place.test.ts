import test from 'node:test'
import assert from 'node:assert/strict'
import { arrange, place } from '../app/ui/react/dash/layout/place'
import { fitStage } from '../app/ui/react/dash/layout/useStage'

test('default size is 3 × 2 and cards flow left to right', () => {
  const { rects, rows } = place([{}, {}, {}, {}, {}])
  assert.deepEqual(rects.map((r) => [r.column, r.row]), [[1, 1], [4, 1], [7, 1], [10, 1], [1, 3]])
  assert.equal(rows, 4)
})

test('sizes from the definition, wrapping when a card does not fit the row', () => {
  const { rects } = place([{ size: { columns: 8, rows: 1 } }, { size: { columns: 6, rows: 1 } }, { size: { columns: 4, rows: 1 } }])
  assert.deepEqual(rects.map((r) => [r.column, r.row]), [[1, 1], [1, 2], [7, 2]])
})

test('cards with `at` are fixed, the others flow around them', () => {
  const { rects, rows } = place([
    { size: { columns: 4, rows: 2 } },
    { at: { column: 5, row: 1, columns: 4, rows: 2 } },
    { size: { columns: 4, rows: 2 } },
    { size: { columns: 4, rows: 2 } },
  ])
  assert.deepEqual(rects.map((r) => [r.column, r.row]), [[1, 1], [5, 1], [9, 1], [1, 3]])
  assert.equal(rows, 4)
})

test('a flowing card never moves ahead of the one before it', () => {
  const { rects } = place([{ size: { columns: 9, rows: 1 } }, { size: { columns: 6, rows: 1 } }, { size: { columns: 3, rows: 1 } }])
  // the 3-wide card would fit at column 10 of row 1, but it comes after the card that wrapped to row 2
  assert.deepEqual(rects.map((r) => [r.column, r.row]), [[1, 1], [1, 2], [7, 2]])
})

test('a fixed card in the way pushes the flow on', () => {
  const { rects } = place([{ at: { column: 1, row: 1, columns: 12, rows: 1 } }, {}])
  assert.deepEqual(rects[1], { column: 1, row: 2, columns: 3, rows: 2 })
})

test('out-of-range sizes and positions are clamped to the grid', () => {
  const { rects } = place([{ size: { columns: 40, rows: 0 } }, { at: { column: 11, row: 1, columns: 6, rows: 1 } }])
  assert.deepEqual(rects[1], { column: 7, row: 1, columns: 6, rows: 1 })
  // the 12-wide card cannot share row 1 with the fixed one
  assert.deepEqual(rects[0], { column: 1, row: 2, columns: 12, rows: 1 })
})

test('empty input', () => {
  assert.deepEqual(place([]), { rects: [], rows: 0 })
})

test('arrange: file order without hidden cards', () => {
  const cards = [{ id: 'a' }, { id: 'b', hidden: true }, { id: 'c' }]
  assert.deepEqual(arrange(cards).map((c) => c.id), ['a', 'c'])
})

test('arrange: a given order puts named cards first and may bring hidden ones back', () => {
  const cards = [{ id: 'a' }, { id: 'b', hidden: true }, { id: 'c' }, { id: 'd' }]
  assert.deepEqual(arrange(cards, ['c', 'b', 'zzz']).map((c) => c.id), ['c', 'b', 'a', 'd'])
})

test('stage fit: scale to the smaller ratio, widen the other direction', () => {
  const wide = fitStage(1920, 1080, 1280, 800)
  assert.equal(wide.compact, false)
  assert.equal(wide.scale, 1.35)
  assert.equal(Math.round(wide.width), 1422)
  assert.equal(wide.height, 800)
})

test('stage fit: under 760 px it is compact (grid behaviour)', () => {
  assert.equal(fitStage(700, 900, 1280, 800).compact, true)
})
