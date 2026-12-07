// The document editor: a <textarea> with a line-number gutter, marks for lines
// with problems and a few keys that help with YAML. Nothing is parsed here
// (the server validates).
//
// Performance: the gutter is ONE text block that changes only when the number
// of lines does; problem marks are a handful of absolutely positioned nodes;
// scrolling is mirrored with a transform on refs, not through React state.
import React from 'react'
import { useTranslation } from 'react-i18next'
import type { DocIssue } from '../types'
import { applyEdit, autoIndent, gutterText, indentSelection, lineCount, offsetOf, outdentSelection } from './editorText'
import type { Edit } from './editorText'
import { gutterMarks } from './issues'
import { MIcon } from './icons'

/** Line height and vertical padding in px; the CSS uses the same numbers (`--ed-mg-lh`, `--ed-mg-pad`). */
const LINE_HEIGHT = 20
const PAD = 10

export interface YamlEditorHandle {
  /** Move the caret to `line:column`, scroll it into view and focus the editor. */
  goto: (line: number, column?: number | null) => void
  focus: () => void
}

export interface YamlEditorProps {
  value: string
  onChange?: (value: string) => void
  readOnly?: boolean
  /** accessible name of the text area */
  label: string
  issues?: readonly DocIssue[]
  /** 1-based inclusive line ranges to tint (the part that differs in a comparison) */
  bands?: readonly { from: number; to: number }[]
  onSave?: () => void
  /** id of an element that describes the editor (the key hints) */
  describedBy?: string
  className?: string
  /** scrolls this 1-based line to the middle when it changes (no focus change) */
  revealLine?: number | null
  /** disables the text area without making it look read-only (a save is running) */
  disabled?: boolean
}

function replaceRange(area: HTMLTextAreaElement, edit: Edit): void {
  area.focus()
  area.setSelectionRange(edit.from, edit.to)
  // execCommand keeps the browser's undo stack; setRangeText is the fallback.
  const done = typeof document.execCommand === 'function' && document.execCommand('insertText', false, edit.insert)
  if (!done) {
    area.setRangeText(edit.insert, edit.from, edit.to, 'end')
    area.dispatchEvent(new Event('input', { bubbles: true }))
  }
  area.setSelectionRange(edit.selStart, edit.selEnd)
}

export const YamlEditor = React.forwardRef<YamlEditorHandle, YamlEditorProps>(function YamlEditor(
  { value, onChange, readOnly, label, issues = [], bands = [], onSave, describedBy, className, disabled, revealLine },
  ref,
) {
  const { t } = useTranslation('extended_dashboards')
  const area = React.useRef<HTMLTextAreaElement>(null)
  const gutter = React.useRef<HTMLDivElement>(null)
  const layer = React.useRef<HTMLDivElement>(null)
  const lines = lineCount(value)

  const mirrorScroll = React.useCallback(() => {
    const el = area.current
    if (!el) return
    if (gutter.current) gutter.current.style.transform = `translateY(${-el.scrollTop}px)`
    if (layer.current) layer.current.style.transform = `translate(${-el.scrollLeft}px, ${-el.scrollTop}px)`
  }, [])
  React.useLayoutEffect(mirrorScroll, [lines, value, mirrorScroll])

  React.useEffect(() => {
    const el = area.current
    if (!el || !revealLine) return
    el.scrollTop = Math.max(0, (revealLine - 1) * LINE_HEIGHT - el.clientHeight / 2 + LINE_HEIGHT)
    mirrorScroll()
  }, [revealLine, mirrorScroll])

  React.useImperativeHandle(ref, () => ({
    focus: () => area.current?.focus(),
    goto: (line, column) => {
      const el = area.current
      if (!el) return
      const offset = offsetOf(el.value, line, column ?? 1)
      el.focus({ preventScroll: true })
      el.setSelectionRange(offset, offset)
      const top = (line - 1) * LINE_HEIGHT
      // Centre the line vertically; bring the column into view horizontally.
      el.scrollTop = Math.max(0, top - el.clientHeight / 2 + LINE_HEIGHT)
      const charWidth = 7.8
      const x = ((column ?? 1) - 1) * charWidth
      if (x < el.scrollLeft || x > el.scrollLeft + el.clientWidth - 40) el.scrollLeft = Math.max(0, x - el.clientWidth / 3)
      mirrorScroll()
    },
  }), [mirrorScroll])

  const onKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    const el = event.currentTarget
    const mod = event.ctrlKey || event.metaKey
    if (mod && !event.shiftKey && event.key.toLowerCase() === 's') {
      event.preventDefault()
      onSave?.()
      return
    }
    if (readOnly) return
    if (event.key === 'Enter' && !mod && !event.shiftKey && !event.altKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      replaceRange(el, autoIndent(el.value, el.selectionStart, el.selectionEnd))
      return
    }
    // `]` needs AltGr on a German keyboard, so Alt may be down as well.
    if (mod && !event.shiftKey && (event.key === ']' || event.key === '[')) {
      event.preventDefault()
      const edit = event.key === ']' ? indentSelection(el.value, el.selectionStart, el.selectionEnd) : outdentSelection(el.value, el.selectionStart, el.selectionEnd)
      if (applyEdit(el.value, edit) !== el.value) replaceRange(el, edit)
    }
  }

  const marks = React.useMemo(() => gutterMarks(issues, lines), [issues, lines])
  const digits = Math.max(3, String(lines).length)
  const numbers = React.useMemo(() => gutterText(lines), [lines])
  const bandStyle = (from: number, to: number): React.CSSProperties => ({ top: PAD + (from - 1) * LINE_HEIGHT, height: (to - from + 1) * LINE_HEIGHT })

  return (
    <div className={`ed-mg-code${readOnly ? ' ed-mg-code--ro' : ''}${className ? ` ${className}` : ''}`} style={{ ['--ed-mg-digits' as string]: digits }}>
      <div className="ed-mg-gutter" aria-hidden="true">
        <div className="ed-mg-gutter__in" ref={gutter}>
          <pre className="ed-mg-gutter__nums">{numbers}</pre>
          {marks.map((mark) => (
            <span key={mark.line} className={`ed-mg-mark ed-mg-mark--${mark.severity}`} style={{ top: PAD + (mark.line - 1) * LINE_HEIGHT }}>
              <MIcon name={mark.severity === 'error' ? 'error_shape' : 'warning_shape'} size={13} />
            </span>
          ))}
        </div>
      </div>
      <div className="ed-mg-field-wrap">
        <div className="ed-mg-bands" aria-hidden="true">
          <div ref={layer} className="ed-mg-bands__in">
            {marks.map((mark) => (
              <span key={mark.line} className={`ed-mg-band ed-mg-band--${mark.severity}`} style={bandStyle(mark.line, mark.line)} />
            ))}
            {bands.map((band) => (
              <span key={`d${band.from}`} className="ed-mg-band ed-mg-band--diff" style={bandStyle(band.from, band.to)} />
            ))}
          </div>
        </div>
        <textarea
          ref={area}
          className="ed-mg-text"
          value={value}
          readOnly={readOnly}
          disabled={disabled}
          spellCheck={false}
          autoCapitalize="off"
          autoCorrect="off"
          autoComplete="off"
          wrap="off"
          aria-label={label}
          aria-describedby={describedBy}
          aria-readonly={readOnly || undefined}
          data-gramm="false"
          onChange={(event) => onChange?.(event.target.value)}
          onKeyDown={onKeyDown}
          onScroll={mirrorScroll}
        />
      </div>
      {marks.length > 0 && <span className="ed-mg-sr">{t('dash.manage.editor.marks', { count: marks.length })}</span>}
    </div>
  )
})
