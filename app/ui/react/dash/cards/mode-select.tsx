// `mode-select` — the house mode (one option active, the others one tap away)
// plus toggle helpers next to it ("child asleep"). Bare, a chip of the header.
import React from 'react'
import type { CardDefinition, CardProps } from '../contract'
import { isUnavailable } from '../format'
import { call, canDo, useLinkOpen } from '../hostApi'
import { Icon } from '../icons'
import { useBusy, useEntity } from '../store'
import { useWords } from '../useWords'
import schema, { attributesOf } from './schemas'

interface ModeOption { value: string; label: string; icon: string }
interface ModeToggleConfig { id: string; label: string; icon: string; entity: string }

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null
const DEFAULT_ICON = 'light_mode'

/** The configured options; without any, the helper's own `options` attribute. */
function optionsOf(config: CardProps['config'], offered: unknown): ModeOption[] {
  const configured = Array.isArray(config.options) ? config.options.filter(isRecord) : []
  if (configured.length) {
    return configured.map((o) => ({
      value: String(o.value),
      label: typeof o.label === 'string' && o.label ? o.label : String(o.value),
      icon: typeof o.icon === 'string' && o.icon ? o.icon : DEFAULT_ICON,
    }))
  }
  return Array.isArray(offered) ? offered.filter((v): v is string => typeof v === 'string').map((v) => ({ value: v, label: v, icon: DEFAULT_ICON })) : []
}

const togglesOf = (config: CardProps['config']): ModeToggleConfig[] =>
  (Array.isArray(config.modes) ? config.modes.filter(isRecord) : []).map((m) => ({
    id: String(m.id),
    label: String(m.label ?? m.id),
    icon: typeof m.icon === 'string' && m.icon ? m.icon : DEFAULT_ICON,
    entity: String(m.entity),
  }))

function Select({ entity, options, allowed }: { entity: string; options: ModeOption[]; allowed: boolean }) {
  const { t } = useWords()
  const state = useEntity(entity)
  const busy = useBusy(entity)
  const linkOpen = useLinkOpen()
  const dead = isUnavailable(state)
  const current = dead ? null : state!.s
  const known = options.some((option) => option.value === current)
  return (
    <div className={`ed-modesel__pill${busy ? ' ed-busy' : ''}`} role="radiogroup" aria-label={t('header.modes')}>
      {/* A mode the helper has but this card does not offer (maintenance …) still shows. */}
      {current && !known && <span className="ed-modesel__opt ed-modesel__opt--on ed-modesel__opt--other">{current}</span>}
      {options.map((option) => {
        const on = option.value === current
        return (
          <button
            key={option.value}
            type="button"
            role="radio"
            aria-checked={on}
            aria-label={option.label}
            className={`ed-modesel__opt ed-live${on ? ' ed-modesel__opt--on' : ' ed-modesel__opt--icon'}`}
            disabled={dead || !allowed || !linkOpen}
            onClick={() => !on && void call(entity, 'select_option', { option: option.value })}
          >
            <Icon name={option.icon} size={18} />
            {on && <span className="ed-clip">{option.label}</span>}
          </button>
        )
      })}
    </div>
  )
}

/** A helper next to the house mode: its name shows while it is on. */
function Toggle({ mode, compact, readonly }: { mode: ModeToggleConfig; compact: boolean; readonly: boolean }) {
  const state = useEntity(mode.entity)
  const busy = useBusy(mode.entity)
  const linkOpen = useLinkOpen()
  const on = state?.s === 'on'
  const action = on ? 'turn_off' : 'turn_on'
  const iconOnly = compact && !on
  return (
    <button
      type="button"
      className={`ed-modesel__opt ed-modesel__toggle ed-live${on ? ' ed-modesel__opt--on ed-modesel__toggle--on' : ''}${iconOnly ? ' ed-modesel__opt--icon' : ''}${busy ? ' ed-busy' : ''}`}
      aria-pressed={on}
      aria-label={mode.label}
      disabled={isUnavailable(state) || readonly || !linkOpen || !canDo(mode.entity, action)}
      onClick={() => void call(mode.entity, action)}
    >
      <Icon name={mode.icon} size={18} />
      {!iconOnly && <span className="ed-clip">{mode.label}</span>}
    </button>
  )
}

function ModeSelect({ config, readonly }: CardProps) {
  const { t } = useWords()
  const entity = typeof config.entity === 'string' && config.entity ? config.entity : null
  const state = useEntity(entity)
  const options = optionsOf(config, state?.a.options)
  const modes = togglesOf(config)
  const allowed = !readonly && canDo(entity, 'select_option')
  if (!entity) {
    if (!modes.length) return null
    return (
      <div className="ed-modesel__pill" role="group" aria-label={t('header.modes')}>
        {modes.map((mode) => <Toggle key={mode.id} mode={mode} compact={false} readonly={readonly} />)}
      </div>
    )
  }
  return (
    <div className="ed-modesel">
      <Select entity={entity} options={options} allowed={allowed} />
      {modes.map((mode) => <Toggle key={mode.id} mode={mode} compact readonly={readonly} />)}
    </div>
  )
}

export const modeSelect: CardDefinition = {
  component: ModeSelect,
  schema: schema('mode-select'),
  attributes: attributesOf('mode-select'),
  chrome: false,
  size: () => ({ columns: 3, rows: 1 }),
}
