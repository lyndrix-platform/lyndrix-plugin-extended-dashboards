// `all-lights` — the whole-house light group as a tile: one switch for all,
// optional chips for light groups (inside, outside, …).
import React from 'react'
import type { CardDefinition, CardProps } from '../contract'
import { isUnavailable, nameOf } from '../format'
import { call, canDo, Icon, useBusy, useEntity, useLinkOpen } from '../hostApi'
import { useWords } from '../useWords'
import { allLightsStatusKey, refsOf, type Ref } from './house/logic'
import { useTileClass } from './house/parts'
import schema, { attributesOf } from './schemas'

function GroupChip({ group }: { group: Ref }) {
  const state = useEntity(group.entity)
  const busy = useBusy(group.entity)
  const linkOpen = useLinkOpen()
  const on = state?.s === 'on'
  const action = on ? 'turn_off' : 'turn_on'
  return (
    <button
      type="button"
      className={`ed-hbtn ed-hbtn--chip ed-hpress ed-live${on ? ' is-on' : ''}${busy ? ' ed-busy' : ''}`}
      aria-pressed={on}
      disabled={isUnavailable(state) || !linkOpen || !canDo(group.entity, action)}
      onClick={() => void call(group.entity, action)}
    >
      <span className="ed-clip">{group.name ?? nameOf(group.entity, state)}</span>
    </button>
  )
}

function AllLights({ config, readonly }: CardProps) {
  const { t } = useWords()
  const entity = String(config.entity)
  const state = useEntity(entity)
  const busy = useBusy(entity)
  const linkOpen = useLinkOpen()
  const down = isUnavailable(state)
  const on = state?.s === 'on'
  const action = on ? 'turn_off' : 'turn_on'
  const groups = refsOf(config.light_groups)
  const className = useTileClass(`ed-alllights${on ? ' is-lit' : ''}${down ? ' is-down' : ''}`)
  return (
    <div className={className}>
      <button
        type="button"
        className={`ed-htile__ic ed-hpress ed-live${busy ? ' ed-busy' : ''}`}
        disabled={down || !linkOpen || !canDo(entity, action)}
        aria-pressed={on}
        aria-label={t(on ? 'tile.all_off' : 'tile.all_on')}
        onClick={() => void call(entity, action)}
      >
        <Icon name={down ? 'error' : 'home'} size={24} />
      </button>
      <h3 className="ed-htile__name ed-clip">{String(config.name ?? t('tile.all_lights'))}</h3>
      <div className="ed-htile__st ed-htile__st--row ed-live">
        <span className="ed-clip">{t(allLightsStatusKey(state))}</span>
        {
          // SAFETY-BADGE: smoke status badge of the `safety` feature (old SmokeBadge: ok / problem / fire), shown after the status text
        }
      </div>
      {groups.length > 0 && (
        <div className="ed-htile__actions">
          {groups.map((group) => <GroupChip key={group.entity} group={group} />)}
        </div>
      )}
      {readonly && <span className="ed-hsr">{t('tile.readonly')}</span>}
    </div>
  )
}

export const allLights: CardDefinition = {
  component: AllLights,
  schema: schema('all-lights'),
  attributes: attributesOf('all-lights'),
  chrome: false,
  ownTitle: true,
  size: () => ({ columns: 3, rows: 2 }),
}
