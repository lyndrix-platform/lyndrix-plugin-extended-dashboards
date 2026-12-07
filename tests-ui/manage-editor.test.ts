import test from 'node:test'
import assert from 'node:assert/strict'
import { applyEdit, autoIndent, gutterText, indentSelection, lineCount, offsetOf, outdentSelection, positionOf } from '../app/ui/react/dash/manage/editorText'

const enter = (text: string, at: number, to = at) => {
  const edit = autoIndent(text, at, to)
  return { text: applyEdit(text, edit), caret: edit.selStart }
}

test('Enter keeps the indentation of the line', () => {
  const text = '    - id: main'
  const r = enter(text, text.length)
  assert.equal(r.text, '    - id: main\n    ')
  assert.equal(r.caret, r.text.length)
})

test('Enter after a colon opens two spaces deeper', () => {
  const r = enter('views:', 6)
  assert.equal(r.text, 'views:\n  ')
  const nested = enter('  cards:  ', 10)
  assert.equal(nested.text, '  cards:  \n    ')
})

test('a comment ending in a colon does not open a block', () => {
  assert.equal(enter('  # note:', 9).text, '  # note:\n  ')
})

test('Enter in the middle of a line splits it and carries the indentation', () => {
  const r = enter('  a: 1', 3)
  assert.equal(r.text, '  a\n  : 1')
  assert.equal(r.caret, 3 + 3)
})

test('Enter with the caret inside the leading spaces carries only the spaces left of it', () => {
  const r = enter('      x', 2)
  assert.equal(r.text, '  \n  ' + '    x')
})

test('Enter replaces a selection', () => {
  const r = enter('a=bcd', 2, 5)
  assert.equal(r.text, 'a=\n')
})

test('indent: caret line, several lines, empty lines stay empty', () => {
  const text = 'a\n\nb\nc'
  const one = indentSelection(text, 0, 0)
  assert.equal(applyEdit(text, one), '  a\n\nb\nc')
  assert.deepEqual([one.selStart, one.selEnd], [2, 2])
  const many = indentSelection(text, 0, text.length)
  assert.equal(applyEdit(text, many), '  a\n\n  b\n  c')
  assert.equal(many.selEnd, text.length + 6)
})

test('indent: a selection ending at column 0 leaves that line alone', () => {
  const text = 'a\nb\nc'
  const edit = indentSelection(text, 0, 4)
  assert.equal(applyEdit(text, edit), '  a\n  b\nc')
})

test('outdent removes at most two spaces, or a tab, and never goes below the line start', () => {
  const text = '    a\n b\n\tc\nd'
  const edit = outdentSelection(text, 0, text.length)
  assert.equal(applyEdit(text, edit), '  a\nb\nc\nd')
  const caret = outdentSelection('  x', 3, 3)
  assert.equal(applyEdit('  x', caret), 'x')
  assert.deepEqual([caret.selStart, caret.selEnd], [1, 1])
  const small = outdentSelection(' x', 1, 1)
  assert.deepEqual([applyEdit(' x', small), small.selStart], ['x', 0])
})

test('line count, gutter text, offsets', () => {
  assert.equal(lineCount(''), 1)
  assert.equal(lineCount('a'), 1)
  assert.equal(lineCount('a\nb\n'), 3)
  assert.equal(gutterText(3), '1\n2\n3')
  const text = 'ab\ncde\n\nf'
  assert.equal(offsetOf(text, 1, 1), 0)
  assert.equal(offsetOf(text, 2, 2), 4)
  assert.equal(offsetOf(text, 2, 99), 6) // past the end of the line: its end
  assert.equal(offsetOf(text, 4, 1), 8)
  assert.equal(offsetOf(text, 9, 1), text.length) // a line past the text
  assert.deepEqual(positionOf(text, 4), { line: 2, column: 2 })
  assert.deepEqual(positionOf(text, 0), { line: 1, column: 1 })
  assert.deepEqual(positionOf(text, 99), { line: 4, column: 2 })
})

test('a 128 KiB text: counting and the gutter stay cheap and exact', () => {
  const line = 'x'.repeat(31) + '\n'
  const text = line.repeat(4096)
  const started = performance.now()
  assert.equal(lineCount(text), 4097)
  assert.equal(gutterText(4097).split('\n').length, 4097)
  assert.ok(performance.now() - started < 200)
})
