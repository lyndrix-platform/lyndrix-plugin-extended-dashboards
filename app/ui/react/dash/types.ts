// Wire types of the dashboard host (docs/api.md, docs/dashboard-format.md).
// Everything here describes what the browser receives, after the host has
// filtered it for the caller: qualified entity ids, resolved `readonly` /
// `confirm` per card, filled-in card ids.

/** The subset of JSON Schema 2020-12 the plugin accepts (docs/dashboard-format.md), plus `x-entity`. */
export interface JSONSchema {
  type?: 'object' | 'array' | 'string' | 'number' | 'integer' | 'boolean'
  properties?: Record<string, JSONSchema>
  required?: string[]
  additionalProperties?: false
  items?: JSONSchema
  enum?: unknown[]
  const?: unknown
  default?: unknown
  minimum?: number
  maximum?: number
  minLength?: number
  maxLength?: number
  minItems?: number
  maxItems?: number
  pattern?: string
  oneOf?: JSONSchema[]
  $ref?: string
  $defs?: Record<string, JSONSchema>
  title?: string
  description?: string
  /** An entity reference (string, or list of strings when set on an array). */
  'x-entity'?: true | { domains?: string[]; control?: true | string[] }
}

/** State of one entity, replaced as a whole by every `state` event. */
export interface EntityState {
  /** the state, e.g. `on`, `21.5`, `unavailable` */
  s: string
  /** only the attributes the host forwards (friendly_name, unit_of_measurement, device_class, … and the card's own) */
  a: Record<string, unknown>
  /** last changed, epoch seconds */
  lc?: number | null
  /** last updated, epoch seconds */
  lu?: number | null
  registry_id?: string | null
}

/** Position in the 12-column grid (1-based). */
export interface At { column: number; row: number; columns: number; rows: number }

/** A card as the browser gets it: the common keys plus the card's own fields. */
export interface CardConfig {
  type: string
  id: string
  name?: string
  /** effective value: card, view and dashboard resolved by the host */
  readonly: boolean
  /** effective value, like `readonly` */
  confirm: boolean
  hidden?: boolean
  at?: At
  [field: string]: unknown
}

export type Region = 'header' | 'cards' | 'side'
export const REGIONS: readonly Region[] = ['header', 'cards', 'side']

export interface ViewDoc {
  id: string
  title: string
  icon?: string
  readonly: boolean
  confirm: boolean
  header: CardConfig[]
  cards: CardConfig[]
  side: CardConfig[]
}

export interface LayoutDoc { type: 'grid' | 'stage'; width?: number; height?: number }

export interface DashboardDoc {
  id: string
  title: string
  icon: string
  nav: boolean
  layout: LayoutDoc
  readonly: boolean
  confirm: boolean
  defaults: { connector?: string }
  connectors: Record<string, { account?: string }>
  /** features by name (night, safety, away, guests) with their client config */
  features: Record<string, unknown>
  views: ViewDoc[]
}

export type ConnectorAccessKind = 'ok' | 'missing' | 'personal_required' | 'unavailable'

export interface ConnectorAccess {
  connector: string
  access: ConnectorAccessKind
  /** connection phase of the connector's account, e.g. `connected` */
  phase: string
  account_kind?: 'shared' | 'personal'
  error?: string | null
}

/** `GET /dashboards/{id}` */
export interface DashboardResponse {
  dashboard: DashboardDoc
  /** ETag of the caller's rights alone (the stream needs it); the HTTP ETag header is the cache validator */
  etag: string
  url: string
  views: string[]
  default_view: string
  /** may the caller switch in this view, by view id */
  can_control: Record<string, boolean>
  /** may the caller run the "away" feature */
  feature_control: boolean
  /** may the caller edit dashboards */
  manage: boolean
  card_types: string[]
  connectors: ConnectorAccess[]
}

/** An entry of `GET /dashboards` */
export interface DashboardSummary {
  id: string
  title: string
  icon: string
  nav: boolean
  views: { id: string; title: string }[]
  default_view: string
  can_control: boolean
  feature_control: boolean
  url: string
}

export interface CardCatalogEntry {
  type: string
  title?: string
  description?: string
  schema: JSONSchema
  attributes?: string[]
}

export interface ConnectorInfo {
  connector: string
  name?: string
  version?: string
  state?: string
  [field: string]: unknown
}

// ─── Stream ───────────────────────────────────────────────────────────────────

export interface SnapshotEvent {
  dashboard: string
  view: string
  etag: string
  states: Record<string, EntityState>
  connectors: ConnectorAccess[]
}
export type StateEvent = Record<string, EntityState | null>
export interface StatusEvent { connectors: ConnectorAccess[] }
export interface PingEvent { now: number }
export type ReloadReason = 'access_changed' | 'dashboard_changed' | 'stopping'
export interface ReloadEvent { reason: ReloadReason }
export interface StreamErrorEvent { code: string; message?: string }

/** The four states of the link between this browser and the plugin. */
export type LinkPhase = 'connecting' | 'open' | 'retrying' | 'unavailable'
export interface LinkState {
  phase: LinkPhase
  /** why the stream is `unavailable` (stable API code) */
  code?: string
}

// ─── Timers and notices (unchanged routes GET /timers, GET /notices) ──────────

export interface TimerItem {
  id: number
  label: string
  room: string | null
  client_id: string | null
  duration_seconds: number
  started_at: number
  ends_at: number
  finished: boolean
  source: string
}

export interface NoticeItem {
  id: number
  key: string | null
  text: string
  icon: string
  level: 'info' | 'ok' | 'warn' | 'alert'
  room: string | null
  created_at: number
  expires_at: number | null
}

/** Body of `GET /timers` and of the stream event `timers`. */
export interface TimersBody { now: number; timers: TimerItem[] }
/** Body of `GET /notices` and of the stream event `notices`. */
export interface NoticesBody { notices: NoticeItem[] }

export type QueryKind = 'history' | 'calendar' | 'todo' | 'image' | 'registries'

/** `GET /dashboards/{id}/cards/{card_id}/data` (not in every backend yet). */
export interface CardDataBody<T = unknown> { type: string; data: T; fetched_at: number }
