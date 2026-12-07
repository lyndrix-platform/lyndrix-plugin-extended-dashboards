// The pure parts of the custom-element adapter: which host call an element's
// event means, and the `states` object it is given. Event names are Home
// Assistant's, so a later translation layer only has to pass them on.
import type { EntityState } from './types'

export type HostCommand =
  | { kind: 'more-info'; entityId: string }
  | { kind: 'call'; entity: string; action: string; data: Record<string, unknown> }
  | { kind: 'navigate'; path: string }
  | { kind: 'toast'; text: string }

type Rec = Record<string, unknown>
const isRec = (v: unknown): v is Rec => typeof v === 'object' && v !== null && !Array.isArray(v)
const str = (v: unknown): string | null => (typeof v === 'string' && v ? v : null)

/** First entity id of `target.entity_id` / `entity_id` (a string or a list). */
function targetEntity(...sources: unknown[]): string | null {
  for (const source of sources) {
    if (!isRec(source)) continue
    const id = source.entity_id
    if (typeof id === 'string' && id) return id
    if (Array.isArray(id) && typeof id[0] === 'string') return id[0]
  }
  return null
}

function fromActionConfig(action: Rec, fallbackEntity: string | null): HostCommand | null {
  const entity = str(action.entity) ?? fallbackEntity
  switch (action.action) {
    case 'more-info':
      return entity ? { kind: 'more-info', entityId: entity } : null
    case 'toggle':
      return entity ? { kind: 'call', entity, action: 'toggle', data: {} } : null
    case 'navigate': {
      const path = str(action.navigation_path)
      return path ? { kind: 'navigate', path } : null
    }
    case 'call-service':
    case 'perform-action': {
      const service = str(action.perform_action) ?? str(action.service)
      if (!service) return null
      const dataSource = isRec(action.data) ? action.data : isRec(action.service_data) ? action.service_data : {}
      const target = targetEntity(action.target, dataSource) ?? entity
      if (!target) return null
      const { entity_id: _ignored, ...data } = dataSource
      return { kind: 'call', entity: target, action: service.includes('.') ? service.slice(service.indexOf('.') + 1) : service, data }
    }
    default:
      // `none`, `url` and anything unknown do nothing: an element does not get to open arbitrary URLs.
      return null
  }
}

/** What an element's event asks the host to do; null = nothing (also for `haptic`). */
export function mapElementEvent(name: string, detail: unknown): HostCommand | null {
  const d = isRec(detail) ? detail : {}
  switch (name) {
    case 'hass-more-info': {
      const id = str(d.entityId) ?? str(d.entity_id)
      return id ? { kind: 'more-info', entityId: id } : null
    }
    case 'hass-navigate': {
      const path = str(d.path)
      return path ? { kind: 'navigate', path } : null
    }
    case 'show-toast': {
      const text = str(d.message)
      return text ? { kind: 'toast', text } : null
    }
    case 'hass-action': {
      const config = isRec(d.config) ? d.config : {}
      const gesture = str(d.action) ?? 'tap'
      const action = config[`${gesture}_action`]
      return isRec(action) ? fromActionConfig(action, str(config.entity)) : null
    }
    default:
      return null
  }
}

export const ELEMENT_EVENTS = ['hass-more-info', 'hass-action', 'hass-navigate', 'show-toast', 'haptic'] as const

/** The `states` property: only the card's entities that exist right now. */
export function buildStates(ids: readonly string[], get: (id: string) => EntityState | undefined): Record<string, EntityState> {
  const out: Record<string, EntityState> = {}
  for (const id of ids) {
    const state = get(id)
    if (state) out[id] = state
  }
  return out
}
