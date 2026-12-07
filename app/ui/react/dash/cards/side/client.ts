import { API_BASE } from '../../api'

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

// A timer names its tablet only when that id is in the tablet registry (the
// server answers 404 for an unknown one): the old wall sent `config.tablet`
// from `GET /config?client=`, which the dashboard document does not carry, so
// the registry list is read once instead.
const pending = new Map<string, Promise<boolean>>()

/** Is `client` a registered tablet? Anything unreadable counts as no (the timer then belongs to no tablet). */
export function isRegisteredTablet(client: string): Promise<boolean> {
  let known = pending.get(client)
  if (!known) {
    const token = localStorage.getItem('lyndrix_token')
    known = fetch(`${API_BASE}/tablets`, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
      .then(async (res) => {
        if (!res.ok) throw new Error(String(res.status))
        const body = (await res.json()) as { tablets?: { client_id?: string }[] }
        return (body.tablets ?? []).some((tablet) => tablet.client_id === client)
      })
      .catch(() => {
        pending.delete(client)
        return false
      })
    pending.set(client, known)
  }
  return known
}
