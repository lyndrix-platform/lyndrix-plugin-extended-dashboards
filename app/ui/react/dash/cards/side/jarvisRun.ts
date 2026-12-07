// Jarvis lives as long as the dashboard shows a `jarvis` card, not as long as
// one card instance: the first card that mounts starts it, the last one that
// unmounts stops it (the old wall started it once per page).
//
// The satellite itself is lib/jarvis.ts, unchanged. Its session route
// (`POST /jarvis/session`) needs the plugin's write permission; a caller
// without it gets 403, and then there is nothing to start: the card shows the
// plain "not available" state, with no retry loop and no error.
//
// Why the right is probed first (`dashApi.jarvisAllowed`, one extra POST that
// the satellite repeats): lib/jarvis.ts cannot say "forbidden". Its session
// call discards the error and every failure, a 403 too, becomes
// `connecting` / reason `network` with a retry every few seconds up to 30 s.
// The session route keeps no state on the server, so the probe is harmless.
import { dashApi } from '../../api'
import { jarvisView, startJarvis } from '../../../lib/jarvis'
import { readClient } from './client'

let users = 0
let generation = 0
let stopClient: (() => void) | null = null

async function begin(): Promise<void> {
  const mine = ++generation
  const client = readClient()
  if (client && !(await dashApi.jarvisAllowed(client))) {
    if (mine === generation && users > 0) jarvisView.set({ ...jarvisView.get(), phase: 'off', reason: 'forbidden', detail: null })
    return
  }
  if (mine !== generation || users === 0) return
  stopClient = startJarvis(client)
}

/** Called by every mounted `jarvis` card; returns the release. */
export function acquireJarvis(): () => void {
  users += 1
  if (users === 1) void begin()
  let released = false
  return () => {
    if (released) return
    released = true
    users -= 1
    if (users === 0) {
      generation += 1
      if (stopClient) stopClient()
      else jarvisView.set({ ...jarvisView.get(), phase: 'off', reason: null, detail: null })
      stopClient = null
    }
  }
}
