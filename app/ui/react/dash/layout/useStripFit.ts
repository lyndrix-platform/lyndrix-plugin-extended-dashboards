// The stage's header strip does not wrap: when its parts do not fit, it gives
// up detail in a fixed order instead of overlapping or cutting a part off.
//
//   0  everything                                  (notice chip text already ellipsises to a floor in CSS)
//   1  the date next to the clock goes             (the time stays)
//   2  chip labels collapse to icon + count        (notice text, "n open")
//   3  the house mode shows icons only             (the active mode loses its name)
//
// The level is the lowest one at which the strip no longer overflows; it is
// written to `data-fit` and the rules live in cards/header.css. A label that
// ellipsises narrower than its `data-fit-min` (px) counts as not fitting.
import * as React from 'react'

export const FIT_LEVELS = 3

/** Pure: the first level whose measured overflow is gone (`overflows(level)`), else the last one. */
export function fitLevel(overflows: (level: number) => boolean): number {
  for (let level = 0; level <= FIT_LEVELS; level++) if (!overflows(level)) return level
  return FIT_LEVELS
}

export function useStripFit(deps: unknown): React.RefObject<HTMLDivElement> {
  const ref = React.useRef<HTMLDivElement>(null)
  React.useLayoutEffect(() => {
    const strip = ref.current
    if (!strip) return
    const fit = () => {
      const level = fitLevel((l) => {
        strip.dataset.fit = String(l)
        if (strip.scrollWidth > strip.clientWidth + 1) return true
        // a label squeezed below its floor counts as not fitting (hidden ones have no layout box)
        return Array.from(strip.querySelectorAll<HTMLElement>('[data-fit-min]')).some((el) => el.offsetParent !== null && el.clientWidth < Number(el.dataset.fitMin))
      })
      strip.dataset.fit = String(level)
    }
    fit()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(fit)
    observer.observe(strip)
    for (const child of Array.from(strip.children)) observer.observe(child)
    return () => observer.disconnect()
  }, [deps])
  return ref
}
