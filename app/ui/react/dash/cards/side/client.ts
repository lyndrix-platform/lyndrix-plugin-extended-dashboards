import { DashApiError } from '../../api'

// The tablet id of this browser (`?client=tablet-kitchen`), read the way the
// old wall reads it (PluginApp.tsx): the address first, remembered in
// localStorage so a reload without it still knows.
const CLIENT_KEY = 'extended_dashboards_client'
const CLIENT_PATTERN = /^[a-z0-9][a-z0-9_-]{0,63}$/

export function readClient(): string | null {
  try {
    const fromUrl = new URLSearchParams(window.location.search).get('client')
    if (fromUrl && CLIENT_PATTERN.test(fromUrl)) {
      localStorage.setItem(CLIENT_KEY, fromUrl)
      return fromUrl
    }
    const stored = localStorage.getItem(CLIENT_KEY)
    return stored && CLIENT_PATTERN.test(stored) ? stored : null
  } catch {
    return null
  }
}

// A timer names its tablet when the address says which one this is. The server
// answers 404 to a timer for a tablet it does not know (`create_timer` in
// app/api/router.py: only the tablet lookup raises NotFound; an unknown room is
// a 422), so the first refusal is taken as "not registered": the timer is sent
// again without the tablet and the page does not name it again.
let unregistered = false

/**
 * Create a timer for `client` (null = no tablet) with `create(clientId)`; see
 * the comment above for the fallback. Every other error is the caller's.
 */
export async function createTimerFor(client: string | null, create: (clientId: string | null) => Promise<void>): Promise<void> {
  if (!client || unregistered) return create(null)
  try {
    await create(client)
  } catch (err) {
    if (!(err instanceof DashApiError) || err.status !== 404) throw err
    unregistered = true
    await create(null)
  }
}

/** For tests: forget that the tablet was refused. */
export const resetUnregistered = (): void => {
  unregistered = false
}
