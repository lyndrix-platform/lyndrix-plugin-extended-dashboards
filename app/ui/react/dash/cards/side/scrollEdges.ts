// Which edges of a scrolling list hide more content: `none`, `below`, `above` or `both`.
// A soft fade at exactly those edges tells the user there is more without a scrollbar.
import * as React from 'react'

export type Edges = 'none' | 'below' | 'above' | 'both'

/** Pure: from a scroll position (1 px tolerance for fractional layouts). */
export function edgesOf(scrollTop: number, clientHeight: number, scrollHeight: number): Edges {
  const above = scrollTop > 1
  const below = scrollTop + clientHeight < scrollHeight - 1
  return above && below ? 'both' : above ? 'above' : below ? 'below' : 'none'
}

/** Attach the returned ref to the scrolling element; it reports the edges and follows scrolling and resizing. */
export function useScrollEdges<T extends HTMLElement>(contentKey: unknown): [React.RefObject<T>, Edges] {
  const ref = React.useRef<T>(null)
  const [edges, setEdges] = React.useState<Edges>('none')
  React.useEffect(() => {
    const el = ref.current
    if (!el) return
    const update = () => setEdges(edgesOf(el.scrollTop, el.clientHeight, el.scrollHeight))
    update()
    el.addEventListener('scroll', update, { passive: true })
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(update)
    observer?.observe(el)
    if (el.firstElementChild) observer?.observe(el.firstElementChild)
    return () => {
      el.removeEventListener('scroll', update)
      observer?.disconnect()
    }
  }, [contentKey])
  return [ref, edges]
}
