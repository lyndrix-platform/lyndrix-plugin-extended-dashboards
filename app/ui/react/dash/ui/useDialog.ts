// Behaviour every modal layer shares: Escape (topmost layer only), a focus
// trap, focus moving in and returning, and the page behind going inert.
import * as React from 'react'

const stack: symbol[] = []

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

/**
 * `ref` is the dialog element (it needs `tabIndex={-1}`). Everything inside
 * `.ed-root` that is marked `data-ed-page` or `data-ed-layer` (other than the
 * dialog's own layer) is made inert while the dialog is open.
 */
export function useDialog(ref: React.RefObject<HTMLElement>, onEscape: () => void): void {
  const escape = React.useRef(onEscape)
  escape.current = onEscape

  React.useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    const token = Symbol('layer')
    stack.push(token)
    const previous = document.activeElement as HTMLElement | null

    const root = dialog.closest('.ed-root')
    const own = dialog.closest('[data-ed-layer]')
    const inerted: [HTMLElement, boolean][] = []
    root?.querySelectorAll<HTMLElement>('[data-ed-page], [data-ed-layer]').forEach((el) => {
      if (el === own || el.contains(dialog)) return
      inerted.push([el, el.inert])
      el.inert = true
    })

    const first = dialog.querySelector<HTMLElement>('[data-autofocus]') ?? dialog
    first.focus({ preventScroll: true })

    const onKey = (event: KeyboardEvent) => {
      if (stack[stack.length - 1] !== token) return
      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        escape.current()
      } else if (event.key === 'Tab') {
        const items = [...dialog.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((el) => el.offsetParent !== null || el === document.activeElement)
        if (!items.length) {
          event.preventDefault()
          dialog.focus()
          return
        }
        const firstItem = items[0]
        const last = items[items.length - 1]
        const active = document.activeElement
        if (event.shiftKey && (active === firstItem || active === dialog)) {
          event.preventDefault()
          last.focus()
        } else if (!event.shiftKey && active === last) {
          event.preventDefault()
          firstItem.focus()
        } else if (!dialog.contains(active)) {
          event.preventDefault()
          firstItem.focus()
        }
      }
    }
    // Capture: a layer hears Escape before the page's own handlers.
    window.addEventListener('keydown', onKey, true)
    return () => {
      window.removeEventListener('keydown', onKey, true)
      const at = stack.indexOf(token)
      if (at !== -1) stack.splice(at, 1)
      for (const [el, was] of inerted.reverse()) el.inert = was
      if (previous && document.contains(previous)) previous.focus({ preventScroll: true })
    }
  }, [ref])
}
