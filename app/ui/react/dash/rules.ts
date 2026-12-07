// Per-entity rules of the open view, mirrored from what the host enforces
// (DashboardModel.entity_rules): controllable where a schema field says
// `control`, read-only / confirm as soon as one switching card says so. The
// host checks everything again; this only keeps the UI from offering what
// would be refused, and decides who asks "really?".
import { collectEntities } from './schemaWalk'
import type { EntityRule } from './session'
import type { CardConfig, JSONSchema } from './types'

export function buildRules(
  cards: readonly CardConfig[],
  schemaOf: (type: string) => JSONSchema | undefined,
  canControl: boolean,
): Map<string, EntityRule> {
  const rules = new Map<string, EntityRule>()
  for (const card of cards) {
    const schema = schemaOf(card.type)
    if (!schema) continue
    for (const ref of collectEntities(card, schema)) {
      if (!ref.controllable) continue
      const old = rules.get(ref.id)
      const readonly = card.readonly || !canControl
      rules.set(ref.id, {
        controllable: true,
        readonly: (old?.readonly ?? false) || readonly,
        confirm: (old?.confirm ?? false) || card.confirm,
      })
    }
  }
  return rules
}
