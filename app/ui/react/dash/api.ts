// Typed client for the dashboard host routes (docs/api.md).
//
// Auth: the shell's bearer token from localStorage, in-SPA redirect to /login
// on 401. Errors carry the stable `code` of the host's
// `{"error": {"code", "message", …}}` body.
import type {
  AccessBody, CardsBody, CardDataBody, CheckWriteBody, ConnectorInfo, DashboardResponse, DashboardSummary, DocBody, DocListBody, JarvisSession,
  QueryKind, RevisionBody, RevisionItem, SaveBody, SourceInput, SourceItem, SourcesBody, SyncReport, TimerItem, TimersBody,
  NoticesBody, ValidateBody, PinGrant, PinStatus,
} from './types'

import { parseRetryAfter } from './backoff'

export const PLUGIN_ID = 'lyndrix.plugin.extended_dashboards'
export const API_BASE = `/api/plugins/${PLUGIN_ID}`
/** The PIN approval plugin: the one other plugin the `pin` card talks to. */
export const PIN_API_BASE = '/api/plugins/lyndrix.plugin.pin_approval'
// Same key the shell uses.
export const TOKEN_KEY = 'lyndrix_token'
const REQUEST_TIMEOUT_MS = 15000
// `/action`, `/query` and `/away` may wait for the connector to connect first
// (up to 25 s on the host), so they get more time than everything else.
const CONNECTOR_TIMEOUT_MS = 35000

export class DashApiError extends Error {
  /** HTTP status; 0 when no answer came (network, timeout) */
  status: number
  /** stable code from the body, or one derived from the status (`network`, `timeout`, `unauthorized`) */
  code: string
  /** the host's `detail` (free-form), when it sent one */
  detail?: unknown
  /** validation problems, when the host listed them */
  issues?: unknown[]
  /** the whole `error` object of the body (a conflict carries `current` there) */
  body?: Record<string, unknown>
  /** `Retry-After` of the answer in ms (429, 503), when it sent one */
  retryAfterMs?: number | null
  constructor(status: number, code: string, message: string, detail?: unknown, issues?: unknown[], body?: Record<string, unknown>) {
    super(message)
    this.body = body
    this.name = 'DashApiError'
    this.status = status
    this.code = code
    this.detail = detail
    this.issues = issues
  }
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

/** Turn a failed response into a DashApiError. Reads the body, so call it once. */
export async function errorFromResponse(res: Response): Promise<DashApiError> {
  const fallback = res.status === 401 ? 'unauthorized' : res.status === 403 ? 'forbidden' : res.status === 404 ? 'not_found' : 'http_error'
  let code = fallback
  let message = `HTTP ${res.status}`
  let detail: unknown
  let issues: unknown[] | undefined
  let errorBody: Record<string, unknown> | undefined
  try {
    const body: unknown = await res.json()
    if (isRecord(body) && isRecord(body.error)) {
      if (typeof body.error.code === 'string') code = body.error.code
      if (typeof body.error.message === 'string') message = body.error.message
      detail = body.error.detail
      errorBody = body.error
      if (Array.isArray(body.error.issues)) issues = body.error.issues
    } else if (isRecord(body) && typeof body.error === 'string') {
      // The PIN approval answers {"error": "wrong_pin"} and puts details next to it.
      code = body.error
      message = body.error
      errorBody = body
    } else if (isRecord(body) && isRecord(body.detail) && typeof body.detail.error === 'string') {
      // The same body, wrapped by the web framework.
      code = body.detail.error
      message = body.detail.error
      errorBody = body.detail
    } else if (isRecord(body) && typeof body.detail === 'string') {
      // The core's own guard (missing permission) answers {"detail": "…"}.
      message = body.detail
    }
  } catch { /* not JSON */ }
  const error = new DashApiError(res.status, code, message, detail, issues, errorBody)
  error.retryAfterMs = parseRetryAfter(res.headers.get('Retry-After'))
  return error
}

function authHeaders(): Record<string, string> {
  const token = localStorage.getItem(TOKEN_KEY)
  return token ? { Authorization: `Bearer ${token}` } : {}
}

// In-SPA redirect the shell's router picks up.
function spaRedirect(path: string) {
  window.history.pushState({}, '', path)
  window.dispatchEvent(new PopStateEvent('popstate'))
}

let unauthorizedHandler: (() => boolean) | null = null

/** Let one owner hold back the redirect to /login on a 401 (return true); returns the remover. */
export function setUnauthorizedHandler(fn: (() => boolean) | null): () => void {
  unauthorizedHandler = fn
  return () => {
    if (unauthorizedHandler === fn) unauthorizedHandler = null
  }
}

/** fetch with auth, a timeout and DashApiError for everything that is not 2xx (and 304 when allowed). */
async function request(path: string, init: RequestInit = {}, allow304 = false, timeoutMs = REQUEST_TIMEOUT_MS, base: string = API_BASE): Promise<Response> {
  const controller = new AbortController()
  const outer = init.signal
  const onOuterAbort = () => controller.abort()
  outer?.addEventListener('abort', onOuterAbort)
  const timer = window.setTimeout(() => controller.abort(), timeoutMs)
  let res: Response
  try {
    res = await fetch(`${base}${path}`, {
      ...init,
      headers: { ...authHeaders(), ...(init.headers as Record<string, string> | undefined) },
      signal: controller.signal,
    })
  } catch (err) {
    if (outer?.aborted) throw err
    if (err instanceof DOMException && err.name === 'AbortError') throw new DashApiError(0, 'timeout', 'timeout')
    throw new DashApiError(0, 'network', 'network')
  } finally {
    window.clearTimeout(timer)
    outer?.removeEventListener('abort', onOuterAbort)
  }
  if (res.status === 401) {
    // The PIN approval answers a wrong PIN with 401: that is not a lost login.
    if (base === PIN_API_BASE) {
      const own = await errorFromResponse(res.clone())
      if (own.code === 'wrong_pin') throw own
    }
    // The editor holding unsaved text claims the 401 (see setUnauthorizedHandler): no redirect, the token stays.
    if (unauthorizedHandler?.()) throw new DashApiError(401, 'unauthorized', 'Unauthorized')
    localStorage.removeItem(TOKEN_KEY)
    spaRedirect('/login')
    throw new DashApiError(401, 'unauthorized', 'Unauthorized')
  }
  if (res.status === 304 && allow304) return res
  if (!res.ok) throw await errorFromResponse(res)
  return res
}

const json = (body: unknown): RequestInit => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

const putJson = (body: unknown): RequestInit => ({
  method: 'PUT',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

const enc = encodeURIComponent
/** The route base of a plugin on this core, nothing else (no other origin, no path tricks). */
const PLUGIN_BASE = /^\/api\/plugins\/[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/

export type DashboardFetch =
  | { status: 'ok'; data: DashboardResponse; httpEtag: string | null }
  | { status: 'not_modified' }

export const dashApi = {
  list: async (): Promise<DashboardSummary[]> =>
    ((await (await request('/dashboards')).json()) as { dashboards: DashboardSummary[] }).dashboards,

  /** Sends `If-None-Match` when `httpEtag` is given; a 304 answers `not_modified`. */
  dashboard: async (id: string, httpEtag?: string | null): Promise<DashboardFetch> => {
    const res = await request(`/dashboards/${enc(id)}`, { headers: httpEtag ? { 'If-None-Match': httpEtag } : {} }, true)
    if (res.status === 304) return { status: 'not_modified' }
    return { status: 'ok', data: (await res.json()) as DashboardResponse, httpEtag: res.headers.get('ETag') }
  },

  ticket: async (id: string, view?: string | null, signal?: AbortSignal): Promise<{ ticket: string; expires_in: number; view: string }> =>
    (await request(`/dashboards/${enc(id)}/stream/ticket${view ? `?view=${enc(view)}` : ''}`, { method: 'POST', signal })).json(),

  action: async (
    id: string, entity: string, action: string, data: Record<string, unknown> = {}, confirmed = false,
  ): Promise<void> => {
    await request(`/dashboards/${enc(id)}/action`, json({ entity, action, data, confirmed }), false, CONNECTOR_TIMEOUT_MS)
  },

  /** JSON kinds answer `result`; use `queryImage` for `image`. */
  query: async <T = unknown>(id: string, kind: Exclude<QueryKind, 'image'>, params: Record<string, unknown> = {}): Promise<T> =>
    ((await (await request(`/dashboards/${enc(id)}/query`, json({ kind, params }), false, CONNECTOR_TIMEOUT_MS)).json()) as { result: T }).result,

  queryImage: async (id: string, params: Record<string, unknown>): Promise<Blob> =>
    (await request(`/dashboards/${enc(id)}/query`, json({ kind: 'image', params }), false, CONNECTOR_TIMEOUT_MS)).blob(),

  /**
   * Run the away steps. A backend that checks windows answers `409 confirmation_required` with
   * `error.openings` (`DashApiError.body`) until the call is repeated with `confirmed: true`; a backend that does not
   * never answers 409 and the unconfirmed call (no body, as before) is all there is. `openings` in the answer lists
   * what was open or unknown when the person confirmed.
   */
  away: async (
    id: string, confirmed = false,
  ): Promise<{ ok: boolean; steps: { entity: string; action: string; name?: string; ok: boolean }[]; openings?: { entity: string; name?: string; state: string }[] }> =>
    (await request(`/dashboards/${enc(id)}/away`, confirmed ? json({ confirmed: true }) : { method: 'POST' }, false, CONNECTOR_TIMEOUT_MS)).json(),

  /** Address and token of the Jarvis satellite for tablet `client` (lib/jarvis.ts). */
  jarvisSession: async (client: string): Promise<JarvisSession> =>
    (await request(`/jarvis/session?client=${enc(client)}`, { method: 'POST' })).json(),

  /**
   * May this caller open a Jarvis session for `client`? Only a 403 says no; any
   * other failure is left to the satellite client, which reports it itself.
   *
   * This is a probe and costs one extra `POST /jarvis/session` before the
   * satellite makes its own. It stays because lib/jarvis.ts shows every failed
   * session call, a 403 included, as `connecting` / `network` with endless
   * retries, so "forbidden" cannot be read from the satellite. The route keeps
   * no server state (it returns the address and the token of the settings), so
   * the probe leaves nothing behind.
   */
  jarvisAllowed: async (client: string): Promise<boolean> => {
    try {
      await request(`/jarvis/session?client=${enc(client)}`, { method: 'POST' })
      return true
    } catch (err) {
      return !(err instanceof DashApiError && err.status === 403)
    }
  },

  // The PIN approval (`lyndrix.plugin.pin_approval`). The PIN and the grant in
  // the answer are passed through; neither is kept or logged here.
  pinStatus: async (client: string): Promise<PinStatus> =>
    (await request(`/status?client=${enc(client)}`, {}, false, REQUEST_TIMEOUT_MS, PIN_API_BASE)).json(),
  pinApprove: async (client: string, nonce: string | number, pin: string): Promise<PinGrant> =>
    (await request('/approvals', json({ client, nonce, pin }), false, REQUEST_TIMEOUT_MS, PIN_API_BASE)).json(),
  pinRevoke: async (approvalId: string | number): Promise<void> => {
    await request(`/approvals/${enc(String(approvalId))}`, { method: 'DELETE' }, false, REQUEST_TIMEOUT_MS, PIN_API_BASE)
  },

  /**
   * A JSON request to the routes of another plugin on this core — a connector's
   * `/accounts` (see `accounts_api` in `GET /connectors`) — with this client's
   * login, timeout and errors. `base` must be a plugin base on this origin.
   */
  plugin: async <T>(base: string, path: string, init: { method?: string; body?: unknown; signal?: AbortSignal; slow?: boolean } = {}): Promise<T> => {
    if (!PLUGIN_BASE.test(base)) throw new DashApiError(0, 'invalid_base', 'not a plugin base')
    const res = await request(
      path,
      {
        method: init.method ?? 'GET',
        signal: init.signal,
        ...(init.body === undefined ? {} : { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(init.body) }),
      },
      false,
      init.slow ? CONNECTOR_TIMEOUT_MS : REQUEST_TIMEOUT_MS,
      base,
    )
    return (await res.json()) as T
  },
  connectors: async (): Promise<ConnectorInfo[]> => {
    const body = (await (await request('/connectors')).json()) as { connectors?: ConnectorInfo[] }
    return body.connectors ?? []
  },

  cards: async (): Promise<CardsBody> =>
    (await request('/cards')).json(),

  /**
   * Server-side data of one card. Backends that do not have the route yet
   * answer 404 or 405: that is `null` here, "not available yet", not an error.
   */
  cardData: async <T = unknown>(id: string, cardId: string, view: string, signal?: AbortSignal): Promise<CardDataBody<T> | null> => {
    try {
      const res = await request(`/dashboards/${enc(id)}/cards/${enc(cardId)}/data?view=${enc(view)}`, { signal })
      return (await res.json()) as CardDataBody<T>
    } catch (err) {
      if (err instanceof DashApiError && (err.status === 404 || err.status === 405) ) return null
      throw err
    }
  },

  // The plugin-wide routes behind the timer and notice cards.
  timers: async (): Promise<TimersBody> => (await request('/timers')).json(),
  notices: async (): Promise<NoticesBody> => (await request('/notices')).json(),
  createTimer: async (label: string, seconds: number, clientId: string | null, room: string | null): Promise<{ timer: TimerItem }> =>
    (await request('/timers', json({ label, seconds, client_id: clientId, room }))).json(),
  deleteTimer: async (id: number): Promise<void> => {
    await request(`/timers/${enc(String(id))}`, { method: 'DELETE' })
  },
  dismissNotice: async (id: number): Promise<void> => {
    await request(`/notices/${enc(String(id))}`, { method: 'DELETE' })
  },

  // ── Management (documents, sources, access). Everything here needs `config:manage`. ──

  /** All documents; `kind` and `source` narrow the list. A 403 here means "may not manage". */
  documents: async (query: { kind?: string; source?: string } = {}, signal?: AbortSignal): Promise<DocListBody> => {
    const params = new URLSearchParams()
    if (query.kind) params.set('kind', query.kind)
    if (query.source) params.set('source', query.source)
    const text = params.toString()
    return (await request(`/documents${text ? `?${text}` : ''}`, { signal })).json()
  },

  document: async (source: string, path: string, signal?: AbortSignal): Promise<DocBody> =>
    (await request(`/documents/${enc(source)}/${enc(path)}`, { signal })).json(),

  /** Check a text without storing it. */
  validate: async (body: { text: string; path: string; source?: string | null }, signal?: AbortSignal): Promise<ValidateBody> =>
    (await request('/documents/validate', { ...json(body), signal })).json(),

  /** Without `expectedRevision` the document is created; a stale one is `409 conflict`. */
  saveDocument: async (source: string, path: string, text: string, expectedRevision: number): Promise<SaveBody> =>
    (await request(`/documents/${enc(source)}/${enc(path)}`, { ...putJson({ text, expected_revision: expectedRevision }) })).json(),

  deleteDocument: async (source: string, path: string, expectedRevision: number): Promise<SaveBody> =>
    (await request(`/documents/${enc(source)}/${enc(path)}?expected_revision=${enc(String(expectedRevision))}`, { method: 'DELETE' })).json(),

  revisions: async (source: string, path: string, signal?: AbortSignal): Promise<RevisionItem[]> =>
    ((await (await request(`/documents/${enc(source)}/${enc(path)}/revisions`, { signal })).json()) as { revisions: RevisionItem[] }).revisions,

  revision: async (source: string, path: string, revision: number, signal?: AbortSignal): Promise<RevisionBody> =>
    (await request(`/documents/${enc(source)}/${enc(path)}/revisions/${enc(String(revision))}`, { signal })).json(),

  restoreRevision: async (source: string, path: string, revision: number, expectedRevision: number): Promise<SaveBody> =>
    (await request(`/documents/${enc(source)}/${enc(path)}/revisions/${enc(String(revision))}/restore`, json({ expected_revision: expectedRevision }))).json(),

  sources: async (signal?: AbortSignal): Promise<SourcesBody> => (await request('/sources', { signal })).json(),
  createSource: async (body: SourceInput): Promise<SourceItem> => (await request('/sources', json(body))).json(),
  updateSource: async (name: string, body: SourceInput): Promise<SourceItem> =>
    (await request(`/sources/${enc(name)}`, putJson(body))).json(),
  deleteSource: async (name: string): Promise<{ deleted: string; documents_removed: number }> =>
    (await request(`/sources/${enc(name)}`, { method: 'DELETE' })).json(),
  syncSource: async (name: string): Promise<SyncReport> => (await request(`/sources/${enc(name)}/sync`, { method: 'POST' })).json(),
  checkWrite: async (name: string): Promise<CheckWriteBody> => (await request(`/sources/${enc(name)}/check-write`, { method: 'POST' })).json(),

  /** The `access.yaml` of the source `local` and the registration state. */
  access: async (signal?: AbortSignal): Promise<AccessBody> => (await request('/access', { signal })).json(),
  saveAccess: async (text: string, expectedRevision: number): Promise<SaveBody> =>
    (await request('/access', putJson({ text, expected_revision: expectedRevision }))).json(),
}
