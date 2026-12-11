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
  /** the card package that owns the type (`lyndrix.card.<name>`); null or absent for built-in cards */
  plugin?: string | null
  control?: boolean
}

export type PackState = 'active' | 'leaving' | 'missing' | 'refused'

/** An entry of `packs` in `GET /cards`. */
export interface PackInfo {
  /** null for a refused message without a valid plugin id */
  plugin: string | null
  /** null while the package is not loaded (`missing`, `refused`) */
  version: string | null
  types: string[]
  state: PackState
  problems: { code: string; message: string; types?: string[] }[]
}

/** `GET /cards` */
export interface CardsBody {
  cards: CardCatalogEntry[]
  features: unknown[]
  /** absent on a backend without card packages */
  packs?: PackInfo[]
}

/** One field of a connector's account form (`account_schema.fields[]`, docs/connector-contract.md). */
export interface AccountField {
  key: string
  label: string
  label_key?: string
  type: 'string' | 'secret' | 'url' | 'bool' | 'select'
  required: boolean
  options?: string[]
  help?: string
  help_key?: string
}
export interface AccountSchema {
  fields: AccountField[]
  personal: boolean
  test: boolean
}
/** Where a connector plugin's accounts are managed; `manage` = the caller holds `permission`. */
export interface AccountsApi {
  plugin: string
  base: string
  permission: string
  manage?: boolean
}

export interface ConnectorInfo {
  connector: string
  name?: string
  version?: string
  state?: string
  i18n_namespace?: string | null
  account_schema?: AccountSchema | null
  accounts_api?: AccountsApi | null
  /** the caller's own access to this connector */
  access?: ConnectorAccess
  /** the caller's own resolved account: label and scope, never an id */
  account?: { label: string; scope: string } | null
  [field: string]: unknown
}

/** An account as the connector lists it (`GET <base>/accounts`). Without `accounts.manage` only the first four fields. */
export interface AccountItem {
  id: string
  label: string
  scope?: string
  default?: boolean
  groups?: string[]
  /** which secret fields hold a value: `{token: true}` */
  has?: Record<string, boolean>
  updated_at?: number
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

// ─── Management: documents, sources, access (docs/quellen.md, app/api/sources.py) ──

/** One problem of a document: path inside it, position (1-based, null without text), text, stable code. */
export interface DocIssue {
  path: string
  line: number | null
  column: number | null
  message: string
  code: string
  /** `error` or `warning`; older servers send none, the code decides then (manage/issues.ts) */
  level?: 'error' | 'warning'
}

export type DocKind = 'dashboard' | 'access' | 'legacy'

/** A document the catalog has a problem with (`GET /documents`, per document). */
export interface DocProblem {
  source: string
  path: string
  /** `rejected` (a newer text was refused, the last valid one is served), `invalid`, `duplicate_id` */
  kind: string
  message: string
  issues: DocIssue[]
  since: number | null
}

export interface DocListItem {
  source: string
  path: string
  kind: DocKind
  dashboard_id: string | null
  /** 0: never valid */
  revision: number
  content_hash: string | null
  /** why the last text from the source was refused */
  error: DocIssue[] | null
  error_at: number | null
  updated_at: number | null
  updated_by: string
  problems: DocProblem[]
}

export interface DocListBody { catalog_version: number; documents: DocListItem[] }

/** `GET /documents/{source}/{path}` */
export interface DocBody {
  source: string
  path: string
  kind: DocKind
  dashboard_id: string | null
  content: string
  revision: number
  content_hash: string | null
  error: DocIssue[] | null
  error_at: number | null
  updated_at: number | null
  updated_by: string
  /** `false`: read-only; `null`: never checked, the save attempt decides (older servers send a boolean only) */
  writable: boolean | null
  editable: boolean
  has_history: boolean
  /** the latest text the source delivered and the host refused; `null`/absent: not available (older servers) */
  rejected_content?: string | null
  rejected_hash?: string | null
}

/** Answer of a successful save, delete or restore. */
export interface SaveBody {
  ok: boolean
  status: 'saved' | 'unchanged' | 'deleted'
  message: string
  revision?: number
  content_hash?: string
  /** notes about a document that was saved anyway */
  warnings?: DocIssue[]
}

export interface ValidateBody {
  ok: boolean
  issues: DocIssue[]
  summary: { id?: string; title?: string; views?: number; cards?: number; permissions?: number; roles?: number }
}

export interface RevisionItem { revision: number; content_hash: string; updated_at: number | null; updated_by: string }
export interface RevisionBody extends RevisionItem { content: string }

export type SourceType = 'db' | 'git' | 'path'
export type AuthType = 'none' | 'token' | 'ssh'

export interface SourceConfig {
  url?: string
  branch?: string
  subdir?: string
  interval_minutes?: number
  auth_type?: AuthType
  allow_group_mapping?: boolean
  path?: string
}

export interface SourceItem {
  id: number
  name: string
  type: SourceType
  config: SourceConfig
  /** null: never checked */
  writable: boolean | null
  last_sync_at: number | null
  /** the last sync error, or the reason of a failed write check (`write check: …`) */
  last_error: string | null
  documents: number
  has_secret: boolean
}

export interface SourcesBody { sources: SourceItem[]; leader: boolean }

/** Body of `POST /sources` and `PUT /sources/{name}`; `secret` absent keeps the stored one, `null` deletes it. */
export interface SourceInput {
  name?: string
  type?: SourceType
  config?: SourceConfig
  secret?: string | null
}

export interface SyncReport {
  source: string
  created: string[]
  updated: string[]
  unchanged: number
  removed: string[]
  rejected: Record<string, DocIssue[]>
  notes: string[]
  changed: boolean
}

export interface CheckWriteBody { writable: boolean; detail?: string }

export interface RegistrationProblem {
  code: string
  message: string
  source: string | null
  id: string | null
  level: 'warning' | 'info'
}

export interface Registration {
  supported: boolean
  status: string
  permissions: number
  roles: number
  problems: number
  problem_list?: RegistrationProblem[]
  error?: string
}

/** `GET /access`: the `access.yaml` of the source `local`. */
export interface AccessBody {
  source: string
  path: string
  content: string
  revision: number
  content_hash: string | null
  error: DocIssue[] | null
  registration: Registration
}

/** Where this tablet's Jarvis satellite listens (`POST /jarvis/session`). */
export type JarvisSession =
  | { configured: true; url: string; token: string; client: string; proto: number; sample_rate: number }
  | { configured: false; reason: string }

/** `GET /status?client=` of the PIN approval; times are Unix seconds. */
export interface PinStatus {
  enabled: boolean
  configured: boolean
  locked_until: number | null
  /** Set together with `locked_until` when every tablet is locked until an admin unlocks. */
  scope?: 'global'
  active: { approval_id: string | number; expires_at: number } | null
}

/** `POST /approvals` of the PIN approval. The grant goes to the voice socket and nowhere else. */
export interface PinGrant {
  approval_id: string | number
  expires_at: number
  grant: string
}
