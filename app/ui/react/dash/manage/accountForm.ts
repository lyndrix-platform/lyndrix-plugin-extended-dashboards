// The account form of a connector, as plain functions: what the form holds,
// what it sends, and which field a refusal belongs to. The connector stays the
// judge (docs of each connector, `zugaenge.md`); the checks here only save a
// round trip.
import type { AccountField, AccountItem, AccountSchema } from '../types'

/** The rule every connector applies to an account id. */
const ACCOUNT_ID = /^[a-z0-9][a-z0-9_-]{0,39}$/
const RESERVED_IDS = ['me', 'default']
export const MAX_LABEL = 80
export const MAX_GROUPS = 64
export const MAX_GROUP_NAME = 128

export type IdProblem = 'empty' | 'chars' | 'reserved' | 'exists'

/** `null` when `id` is acceptable for a new account; `taken` lists the ids that exist. */
export function checkAccountId(id: string, taken: readonly string[] = []): IdProblem | null {
  if (!id) return 'empty'
  if (RESERVED_IDS.includes(id)) return 'reserved'
  if (!ACCOUNT_ID.test(id)) return 'chars'
  if (taken.includes(id)) return 'exists'
  return null
}

/** Group names from a comma or line separated text: trimmed, without blanks and repeats, in order. */
export function parseGroups(text: string): string[] {
  const out: string[] = []
  for (const part of text.split(/[,\n]/)) {
    const name = part.trim()
    if (name && !out.includes(name)) out.push(name)
  }
  return out
}

/** What the form holds per schema field: text for everything but `bool`. */
export type FieldValues = Record<string, string | boolean>

export interface FormState {
  id: string
  label: string
  groups: string
  default: boolean
  values: FieldValues
}

/**
 * The form for a new account, or for `account` when it is edited. A secret is
 * never prefilled — the connector never returns one. A `bool` starts switched
 * on for a new account (the page knows no defaults; it always sends the field,
 * so what the form shows is what gets stored).
 */
export function initialForm(schema: AccountSchema, account?: AccountItem): FormState {
  const values: FieldValues = {}
  for (const field of schema.fields) {
    const stored = account?.[field.key]
    if (field.type === 'bool') values[field.key] = account ? stored === true : true
    else if (field.type === 'secret') values[field.key] = ''
    else values[field.key] = typeof stored === 'string' ? stored : ''
  }
  return {
    id: account?.id ?? '',
    label: account?.label ?? '',
    groups: (account?.groups ?? []).join(', '),
    default: account?.default === true,
    values,
  }
}

const text = (form: FormState, field: AccountField): string => {
  const value = form.values[field.key]
  return typeof value === 'string' ? value : ''
}

/** The schema values as the connector takes them. A secret left empty is not sent: the stored one stays. */
function schemaValues(schema: AccountSchema, form: FormState, account: AccountItem | undefined): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  for (const field of schema.fields) {
    if (field.type === 'bool') {
      out[field.key] = form.values[field.key] === true
    } else if (field.type === 'secret') {
      const value = text(form, field)
      if (value) out[field.key] = value
    } else {
      const value = text(form, field).trim()
      // An optional text left empty is only sent to clear a stored value.
      if (value || (typeof account?.[field.key] === 'string' && account[field.key] !== '')) out[field.key] = value
    }
  }
  return out
}

/** The body of `PUT <base>/accounts/{id}`; `account` is the stored one when editing. */
export function buildAccountBody(schema: AccountSchema, form: FormState, account?: AccountItem): Record<string, unknown> {
  return {
    label: form.label.trim(),
    ...schemaValues(schema, form, account),
    groups: parseGroups(form.groups),
    default: form.default,
  }
}

/**
 * The body of `POST <base>/accounts/test`: the entered schema values; for a
 * stored account also its `id`, so the connector fills what was left out (the
 * token) from what it has.
 */
export function buildTestBody(schema: AccountSchema, form: FormState, account?: AccountItem): Record<string, unknown> {
  return { ...(account ? { id: account.id } : {}), ...schemaValues(schema, form, account) }
}

export type FormProblem = 'required' | 'label_long' | 'groups_many' | 'group_long' | IdProblem
/** Keys of the form: `id`, `label`, `groups`, or a schema field. */
export type FormErrors = Record<string, FormProblem>

/** Problems the page can see itself. `account` present = editing (id fixed, secrets may stay empty). */
export function checkForm(schema: AccountSchema, form: FormState, account: AccountItem | undefined, taken: readonly string[]): FormErrors {
  const found: FormErrors = {}
  if (!account) {
    const idProblem = checkAccountId(form.id, taken)
    if (idProblem) found.id = idProblem
  }
  const label = form.label.trim()
  if (!label) found.label = 'required'
  else if (label.length > MAX_LABEL) found.label = 'label_long'
  for (const field of schema.fields) {
    if (!field.required || field.type === 'bool') continue
    if (field.type === 'secret') {
      const stored = account?.has?.[field.key] === true
      if (!text(form, field) && !stored) found[field.key] = 'required'
    } else if (!text(form, field).trim()) found[field.key] = 'required'
  }
  const groups = parseGroups(form.groups)
  if (groups.length > MAX_GROUPS) found.groups = 'groups_many'
  else if (groups.some((name) => name.length > MAX_GROUP_NAME)) found.groups = 'group_long'
  return found
}

/** A copy of the form without any secret, for the state kept after a request. */
export function withoutSecrets(schema: AccountSchema, form: FormState): FormState {
  const values = { ...form.values }
  for (const field of schema.fields) if (field.type === 'secret') values[field.key] = ''
  return { ...form, values }
}

/**
 * The form key a refusal of the connector belongs to, or null for the whole
 * form. The connector names the field in `error.field`; the id is in the path.
 */
export function fieldOfAccountError(error: { code: string; body?: Record<string, unknown> }, schema: AccountSchema): string | null {
  if (error.code === 'invalid_id') return 'id'
  const field = error.body?.field
  if (typeof field !== 'string' || !field) return null
  if (field === 'id' || field === 'label' || field === 'groups') return field
  return schema.fields.some((f) => f.key === field) ? field : null
}

export type TestOutcome = 'auth_failed' | 'unreachable' | 'wrong_service' | 'rate_limited' | 'other'

/**
 * What a failed test means, from the connector's coarse code (`auth_failed`,
 * `unreachable`, `not_<service>`, `rate_limited`). Unknown codes are `other`
 * and shown with the code itself.
 */
export function testOutcome(code: string): TestOutcome {
  if (code === 'auth_failed' || code === 'unreachable' || code === 'rate_limited') return code
  if (/^not_[a-z0-9_]+$/.test(code) && code !== 'not_found') return 'wrong_service'
  return 'other'
}

/** `record` without `key` (a new object; the given one is not changed). */
export function withoutKey<T>(record: Record<string, T>, key: string): Record<string, T> {
  const { [key]: _dropped, ...rest } = record
  return rest
}
