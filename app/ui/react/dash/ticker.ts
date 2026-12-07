// One interval for everyone, running only while someone listens. A component
// reads a derived string, so it re-renders when the text it shows changes: a
// clock at minute resolution renders once a minute although the ticker runs
// every second.
import * as React from 'react'

const listeners = new Set<() => void>()
let handle: ReturnType<typeof setInterval> | undefined

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  if (handle === undefined) {
    handle = setInterval(() => {
      listeners.forEach((l) => l())
    }, 1000)
  }
  return () => {
    listeners.delete(listener)
    if (!listeners.size && handle !== undefined) {
      clearInterval(handle)
      handle = undefined
    }
  }
}

/** Re-evaluates `compute` every second; re-renders only when its result changes. */
export function useTicking<T extends string | number | boolean>(compute: () => T): T {
  const ref = React.useRef(compute)
  ref.current = compute
  return React.useSyncExternalStore(subscribe, () => ref.current())
}
