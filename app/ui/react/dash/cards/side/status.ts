// Pure helpers of the `checks` and `pipeline` cards: the shapes the host's
// card-data route answers (docs/api.md, app/logic/card_data.py) and the small
// derivations on them.

export interface CheckResult { name: string; ok: boolean; ms: number | null; detail: string | null }
export interface ChecksData { now: number; nodes: CheckResult[]; apps: CheckResult[] }

export type PipelineStatus = 'waiting' | 'work' | 'open' | 'review'
export interface PipelineTask { title: string; status: PipelineStatus; project?: string; updated?: string }
export interface PipelineData { configured: boolean; tasks: PipelineTask[]; errors?: string[]; error?: string }

/** How many checks of both lists failed. */
export const downCount = (data: Pick<ChecksData, 'nodes' | 'apps'> | null): number =>
  data ? [...data.nodes, ...data.apps].filter((r) => !r.ok).length : 0

/** A temperature reads calm below 65 degrees, warm to 80, hot above. */
export function temperatureTone(value: number): 'ok' | 'warm' | 'hot' {
  return value >= 80 ? 'hot' : value >= 65 ? 'warm' : 'ok'
}

/** What a pipeline answer says when there is nothing to list: the reason, or null for "just empty". */
export function pipelineNote(data: PipelineData): 'setup' | 'failed' | 'empty' | null {
  if (!data.configured) return 'setup'
  if (data.tasks.length > 0) return null
  return data.errors && data.errors.length > 0 ? 'failed' : 'empty'
}

/** The rows of a check list: result by position (the host answers in the order of the configuration). */
export function resultAt(list: readonly CheckResult[] | undefined, index: number, name: string): CheckResult | undefined {
  const byPosition = list?.[index]
  if (byPosition && byPosition.name === name) return byPosition
  return list?.find((r) => r.name === name) ?? byPosition
}
