// Jarvis lives as long as the dashboard shows a `jarvis` card, not as long as
// one card instance: the first card that mounts starts it, the last one that
// unmounts stops it (the old wall started it once per page).
//
// The satellite itself is lib/jarvis.ts, unchanged. Its session route
// (`POST /jarvis/session`) needs the plugin's write permission; a caller
// without it gets 403, and then there is nothing to start: the card shows the
// plain "not available" state, with no retry loop and no error.
import { API_BASE } from '../../api'
import { jarvisView, startJarvis } from '../../../lib/jarvis'
import { readClient } from './client'

const TOKEN_KEY = 'lyndrix_token'

let users = 0
let generation = 0
let stopClient: (() => void) | null = null

/** Does the caller hold the right to open a session? Anything but a 403 counts as yes (the client handles the rest). */
async function mayOpenSession(client: string): Promise<boolean> {
  const token = localStorage.getItem(TOKEN_KEY)
  try {
    const res = await fetch(`${API_BASE}/jarvis/session?client=${encodeURIComponent(client)}`, {
      method: 'POST',
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
    return res.status !== 403
  } catch {
    return true
  }
}

async function begin(): Promise<void> {
  const mine = ++generation
  const client = readClient()
  if (client && !(await mayOpenSession(client))) {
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
