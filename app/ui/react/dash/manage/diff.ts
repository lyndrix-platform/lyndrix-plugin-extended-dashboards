// The one block of lines that differs between two texts, found by trimming the
// common start and end. Cheap enough for 4000 lines and good enough to show
// where two versions of a document part ways.

export interface Range { from: number; to: number }

/** 1-based inclusive line ranges of the differing block in `a` and in `b`; null when the texts are equal. */
export function changedBlock(a: string, b: string): { a: Range | null; b: Range | null } | null {
  if (a === b) return null
  const x = a.split('\n')
  const y = b.split('\n')
  let start = 0
  while (start < x.length && start < y.length && x[start] === y[start]) start++
  let endX = x.length - 1
  let endY = y.length - 1
  while (endX >= start && endY >= start && x[endX] === y[endY]) {
    endX--
    endY--
  }
  return {
    a: endX >= start ? { from: start + 1, to: endX + 1 } : null,
    b: endY >= start ? { from: start + 1, to: endY + 1 } : null,
  }
}
