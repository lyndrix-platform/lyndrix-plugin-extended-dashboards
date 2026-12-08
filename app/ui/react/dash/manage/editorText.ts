// Pure text operations of the YAML editor: what Enter, Ctrl+] and Ctrl+[ do,
// and how a line/column from the server maps to a caret position. No DOM, so
// the rules are testable in Node. Every function returns an `Edit`: replace
// `[from, to)` of the original text with `insert`, then select
// `[selStart, selEnd]` in the new text.

export interface Edit {
  from: number
  to: number
  insert: string
  selStart: number
  selEnd: number
}

export const INDENT = '  '

/** Apply an edit to a text (the component applies it to the textarea instead). */
export function applyEdit(text: string, edit: Edit): string {
  return text.slice(0, edit.from) + edit.insert + text.slice(edit.to)
}

const lineStart = (text: string, offset: number): number => text.lastIndexOf('\n', offset - 1) + 1
const lineEnd = (text: string, offset: number): number => {
  const at = text.indexOf('\n', offset)
  return at === -1 ? text.length : at
}

/**
 * Enter: a new line with the indentation of the current line, two spaces more
 * when the text before the caret ends in `:` (a YAML mapping opens). With the
 * caret inside the leading spaces only the spaces left of it are carried.
 * A selection is replaced, like a plain Enter does.
 */
export function autoIndent(text: string, selStart: number, selEnd: number): Edit {
  const start = lineStart(text, selStart)
  const before = text.slice(start, selStart)
  const leading = /^[ ]*/.exec(before)?.[0] ?? ''
  const opens = before.trimEnd().endsWith(':') && !/^\s*#/.test(before)
  const indent = leading + (opens ? INDENT : '')
  const insert = `\n${indent}`
  const caret = selStart + insert.length
  return { from: selStart, to: selEnd, insert, selStart: caret, selEnd: caret }
}

interface Block {
  /** offset of the first selected line's start */
  from: number
  /** offset of the last selected line's end (without its newline) */
  to: number
  lines: string[]
}

/** The whole lines a selection touches; a selection ending at column 0 of a line does not include that line. */
function blockOf(text: string, selStart: number, selEnd: number): Block {
  const from = lineStart(text, selStart)
  const lastOffset = selEnd > selStart && text[selEnd - 1] === '\n' ? selEnd - 1 : selEnd
  const to = lineEnd(text, lastOffset)
  return { from, to, lines: text.slice(from, to).split('\n') }
}

/** Ctrl+]: two spaces more on every non-empty line of the selection (or the caret's line). */
export function indentSelection(text: string, selStart: number, selEnd: number): Edit {
  const { from, to, lines } = blockOf(text, selStart, selEnd)
  const out = lines.map((line) => (line.trim() ? INDENT + line : line))
  const added = out.reduce((n, line, i) => n + line.length - lines[i].length, 0)
  const firstGrew = lines[0].trim() ? INDENT.length : 0
  const collapsed = selStart === selEnd
  return {
    from,
    to,
    insert: out.join('\n'),
    selStart: selStart + firstGrew,
    selEnd: collapsed ? selStart + firstGrew : selEnd + added,
  }
}

/** Ctrl+[: up to two leading spaces (or one tab) less on every line of the selection. */
export function outdentSelection(text: string, selStart: number, selEnd: number): Edit {
  const { from, to, lines } = blockOf(text, selStart, selEnd)
  const removed = lines.map((line) => {
    if (line.startsWith('\t')) return 1
    const spaces = /^ */.exec(line)?.[0].length ?? 0
    return Math.min(INDENT.length, spaces)
  })
  const out = lines.map((line, i) => line.slice(removed[i]))
  const total = removed.reduce((a, b) => a + b, 0)
  const column = selStart - from
  const newStart = Math.max(from, selStart - Math.min(removed[0], column))
  const collapsed = selStart === selEnd
  return {
    from,
    to,
    insert: out.join('\n'),
    selStart: newStart,
    selEnd: collapsed ? newStart : Math.max(newStart, selEnd - total),
  }
}

/** Number of lines (a text ending in a newline has one more, empty line, as an editor shows it). */
export function lineCount(text: string): number {
  let count = 1
  for (let at = text.indexOf('\n'); at !== -1; at = text.indexOf('\n', at + 1)) count++
  return count
}

/** The text of a line-number gutter: "1\n2\n…\nN" as one block. */
export function gutterText(count: number): string {
  let out = '1'
  for (let i = 2; i <= count; i++) out += `\n${i}`
  return out
}

/** Offset of `line:column` (1-based; a column past the end of the line lands at its end). Lines past the end land at the end. */
export function offsetOf(text: string, line: number, column: number): number {
  let offset = 0
  for (let n = 1; n < line; n++) {
    const at = text.indexOf('\n', offset)
    if (at === -1) return text.length
    offset = at + 1
  }
  return Math.min(offset + Math.max(0, column - 1), lineEnd(text, offset))
}

/** 1-based line and column of an offset. */
export function positionOf(text: string, offset: number): { line: number; column: number } {
  const clamped = Math.max(0, Math.min(offset, text.length))
  let line = 1
  let last = -1
  for (let at = text.indexOf('\n'); at !== -1 && at < clamped; at = text.indexOf('\n', at + 1)) {
    line++
    last = at
  }
  return { line, column: clamped - last }
}
