// Scaling of the fixed stage, as `useStage` in PluginApp.tsx does it for the
// old wall: a stage of `width × height` is drawn at its own size and scaled as
// a whole to the room it gets, so a card is the same share of the screen on
// every device. Room left over in one direction (a 16:9 screen, a visible
// status bar) widens the stage instead of leaving bars. Under 760 px the
// stage would be unreadably small: `compact` says "fall back to the grid".
import * as React from 'react'

/** Below this width the fixed stage falls back to the grid behaviour. */
export const COMPACT_BELOW = 760

export interface StageBox { width: number; height: number; scale: number; compact: boolean; hostHeight: number }

/** Pure: the stage box for a host of `hostWidth × hostHeight` and a reference stage. */
export function fitStage(hostWidth: number, hostHeight: number, refWidth: number, refHeight: number): StageBox {
  if (hostWidth < COMPACT_BELOW) return { width: hostWidth, height: hostHeight, scale: 1, compact: true, hostHeight }
  const scale = Math.min(hostWidth / refWidth, hostHeight / refHeight)
  return { width: hostWidth / scale, height: hostHeight / scale, scale, compact: false, hostHeight }
}

export function useStage(host: React.RefObject<HTMLDivElement>, refWidth: number, refHeight: number, full: boolean): StageBox {
  const [box, setBox] = React.useState<StageBox>({ width: refWidth, height: refHeight, scale: 1, compact: false, hostHeight: refHeight })
  React.useLayoutEffect(() => {
    const element = host.current
    if (!element) return
    const measure = () => {
      const rect = element.getBoundingClientRect()
      const hostHeight = full ? window.innerHeight : Math.max(420, window.innerHeight - rect.top - 16)
      setBox(fitStage(rect.width, hostHeight, refWidth, refHeight))
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    window.addEventListener('resize', measure)
    return () => {
      observer.disconnect()
      window.removeEventListener('resize', measure)
    }
  }, [host, refWidth, refHeight, full])
  return box
}
