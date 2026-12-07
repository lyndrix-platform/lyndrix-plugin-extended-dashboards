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
