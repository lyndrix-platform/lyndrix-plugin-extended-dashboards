// Issues of a document as the server reports them (docs/dashboard-format.md,
// "Fehler"): sorting them, telling warnings from errors and marking lines.
import type { DocIssue } from '../types'

export type Severity = 'error' | 'warning'

/**
 * Codes that are warnings, not errors. Servers that do not send `level` yet
 * answer one list without it, so the code decides then; a `level`, when
 * present, wins.
 */
export const WARNING_CODES: ReadonlySet<string> = new Set(['permission_undeclared'])

export function severityOf(issue: Pick<DocIssue, 'code' | 'level'>): Severity {
  if (issue.level === 'warning' || issue.level === 'error') return issue.level
  return WARNING_CODES.has(issue.code) ? 'warning' : 'error'
}

/** The locale key (inside the namespace) of the German/English text of an issue code. */
export const issueTextKey = (code: string): string => `dash.manage.issue.${code}`

/** How many errors a list holds; a list of warnings only counts as it is (callers use it for "n errors"). */
export const countErrors = (issues: readonly DocIssue[] | null | undefined): number =>
  (issues ?? []).filter((i) => severityOf(i) === 'error').length

/** Errors first, then warnings; inside a group by position (issues without a line last), stable otherwise. */
export function sortIssues(issues: readonly DocIssue[]): DocIssue[] {
  const rank = (i: DocIssue) => (severityOf(i) === 'error' ? 0 : 1)
  return issues
    .map((issue, index) => ({ issue, index }))
    .sort((a, b) => {
      const bySeverity = rank(a.issue) - rank(b.issue)
      if (bySeverity) return bySeverity
      const la = a.issue.line ?? Number.MAX_SAFE_INTEGER
      const lb = b.issue.line ?? Number.MAX_SAFE_INTEGER
      return la - lb || (a.issue.column ?? 0) - (b.issue.column ?? 0) || a.index - b.index
    })
    .map((x) => x.issue)
}

export interface Split {
  errors: DocIssue[]
  warnings: DocIssue[]
}

export function splitIssues(issues: readonly DocIssue[]): Split {
  const sorted = sortIssues(issues)
  return { errors: sorted.filter((i) => severityOf(i) === 'error'), warnings: sorted.filter((i) => severityOf(i) === 'warning') }
}

/** line → strongest severity on that line (an error beats a warning). Issues without a line are left out. */
export function issuesByLine(issues: readonly DocIssue[]): Map<number, Severity> {
  const out = new Map<number, Severity>()
  for (const issue of issues) {
    if (issue.line == null || issue.line < 1) continue
    const severity = severityOf(issue)
    if (out.get(issue.line) !== 'error') out.set(issue.line, severity)
  }
  return out
}

/** Marks for the gutter: lines beyond the text are dropped (the server may be one edit behind). */
export function gutterMarks(issues: readonly DocIssue[], lines: number): { line: number; severity: Severity }[] {
  return [...issuesByLine(issues)]
    .filter(([line]) => line <= lines)
    .map(([line, severity]) => ({ line, severity }))
    .sort((a, b) => a.line - b.line)
}

/** Normalise a body from the server: keep only well-formed issues. */
export function readIssues(raw: unknown): DocIssue[] {
  if (!Array.isArray(raw)) return []
  const out: DocIssue[] = []
  for (const item of raw) {
    if (typeof item !== 'object' || item === null) continue
    const r = item as Record<string, unknown>
    if (typeof r.message !== 'string') continue
    out.push({
      path: typeof r.path === 'string' ? r.path : '',
      line: typeof r.line === 'number' ? r.line : null,
      column: typeof r.column === 'number' ? r.column : null,
      message: r.message,
      code: typeof r.code === 'string' ? r.code : '',
      ...(r.level === 'error' || r.level === 'warning' ? { level: r.level } : {}),
    })
  }
  return out
}
