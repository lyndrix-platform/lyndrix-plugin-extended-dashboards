// Error codes of the dashboard API and the text each one gets.
//
// Every code of docs/api.md (and the client-side ones: `network`, `timeout`,
// `unauthorized`) maps to a key under `dash.errors.` in the locale files. The
// server's `message` is for humans reading logs, not for the screen: the UI
// shows the translated text and at most the message as a quiet second line.

/** Codes that have their own text. Keep in step with `dash.errors` in the locales. */
export const KNOWN_ERROR_CODES = [
  // action / query / away
  'invalid_body', 'too_large', 'dashboard_not_found', 'entity_not_found', 'view_not_found',
  'control_forbidden', 'not_controllable', 'readonly', 'action_not_allowed', 'action_not_declared', 'no_access',
  'confirmation_required', 'bad_parameter', 'bad_query', 'bad_entity', 'rate_limited', 'not_connected',
  'connector_unavailable', 'not_ready', 'rejected', 'bad_reply', 'timeout',
  'feature_control_forbidden', 'feature_not_configured', 'manage_required',
  // stream
  'grant_changed', 'too_many_streams', 'stream_capacity', 'stream_not_available', 'stream_needs_user',
  // client side
  'network', 'unauthorized',
] as const

const KNOWN = new Set<string>(KNOWN_ERROR_CODES)

/** Locale key (inside the namespace) for an error; never undefined. */
export function errorTextKey(code: string | null | undefined, status = 0, detail?: unknown): string {
  // The service rejects the stored credentials: retrying does not help, the access has to be checked.
  if (code === 'not_connected' && detail === 'auth_failed') return 'dash.errors.auth_failed'
  if (code && KNOWN.has(code)) return `dash.errors.${code}`
  if (status === 0) return 'dash.errors.network'
  if (status === 401) return 'dash.errors.unauthorized'
  if (status === 403) return 'dash.errors.forbidden'
  if (status === 404) return 'dash.errors.not_found'
  if (status === 429) return 'dash.errors.rate_limited'
  return 'dash.errors.generic'
}

/** Why a stream is unavailable (shown as one line under the chrome). */
export function streamNoteKey(code: string | undefined): string {
  switch (code) {
    case 'stream_not_available': return 'dash.stream.not_available'
    case 'stream_needs_user': return 'dash.stream.needs_user'
    case 'too_many_streams': return 'dash.stream.too_many'
    case 'stream_capacity': return 'dash.stream.capacity'
    default: return 'dash.stream.unavailable'
  }
}

/** Stream error codes that are final for this login (no retry at all). */
export const STREAM_FINAL_CODES: ReadonlySet<string> = new Set(['stream_not_available', 'stream_needs_user'])
/** Stream error codes that clear up by themselves; retried slowly. */
export const STREAM_BUSY_CODES: ReadonlySet<string> = new Set(['too_many_streams', 'stream_capacity'])

/** Codes of the management routes that have their own text under `dash.manage.errors.`. */
const MANAGE_CODES = new Set([
  'conflict', 'invalid_document', 'read_only', 'write_failed', 'invalid_source', 'invalid_secret', 'invalid_path', 'sync_failed',
  'no_credential', 'revision_required', 'limit', 'not_found', 'invalid', 'too_large', 'not_ready', 'network', 'timeout', 'forbidden',
  'invalid_body', 'source_busy',
])

/** Text for a failed management request: a management code first, then the runtime's own table. */
export function errorKey(err: { code: string; status: number }): string {
  if (MANAGE_CODES.has(err.code)) return `dash.manage.errors.${err.code}`
  return errorTextKey(err.code, err.status)
}
