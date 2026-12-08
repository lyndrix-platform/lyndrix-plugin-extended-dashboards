// What the host module-level code needs to know about the page that is open:
// which dashboard and view calls and queries belong to, and the per-entity
// rules (controllable / readonly / confirm) derived from the view's cards.
// Set by the dashboard page, read by `call`, `query`, `openMore`, `useCardData`.
import { ValueStore } from './kv'

export interface EntityRule {
  /** some card lets the user switch this entity (schema `x-entity.control`) */
  controllable: boolean
  /** every switching card is read-only, or the caller may not switch in this view */
  readonly: boolean
  /** a switching card asks first */
  confirm: boolean
  /** actions every switching place allows; null = everything the connector declares for the domain */
  actions: readonly string[] | null
}

export interface Session {
  dashboardId: string
  view: string
  rules: ReadonlyMap<string, EntityRule>
}

const session = new ValueStore<Session | null>(null)

export const getSession = (): Session | null => session.get()
export const setSession = (next: Session | null): void => session.set(next)
export const subscribeSession = session.subscribe

/**
 * May this action be offered for the entity in the open view? False for an
 * entity no card lets the user switch, for a read-only one, and for an action
 * outside the allowed list. The host checks again; this only keeps controls
 * from offering what would be refused. (The link being open and the entity
 * being available are separate questions: `useLinkOpen`, the entity's state.)
 */
export function canDo(entity: string | null | undefined, action: string): boolean {
  if (!entity) return false
  const rule = session.get()?.rules.get(entity)
  if (!rule || !rule.controllable || rule.readonly) return false
  return rule.actions === null || rule.actions.includes(action)
}
