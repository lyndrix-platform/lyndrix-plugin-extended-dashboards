// The generic entity dialog behind `openMore(entityId)`: name, state with unit,
// last change, the attributes the host forwards as a definition list; for a
// light that a card lets the user switch also an on/off control.
import React from 'react'
import { useTranslation } from 'react-i18next'
import { call } from '../actions'
import { describeState, defaultIcon, domainOf, nameOf } from '../format'
import type { Words } from '../format'
import { Icon } from '../icons'
import { getSession } from '../session'
import { useBusy, useEntity, useLinkOpen } from '../store'
import { Sheet } from './Sheet'

/** Attributes that are already shown elsewhere in the dialog, or are noise. */
const HIDDEN_ATTRIBUTES = new Set(['friendly_name', 'icon', 'entity_picture', 'supported_features', 'unit_of_measurement'])

function attributeValue(value: unknown, lang: string, yes: string, no: string): string {
  if (typeof value === 'number') return new Intl.NumberFormat(lang, { maximumFractionDigits: 3 }).format(value)
  if (typeof value === 'boolean') return value ? yes : no
  if (Array.isArray(value)) return value.map((v) => (typeof v === 'object' ? JSON.stringify(v) : String(v))).join(', ')
  if (value !== null && typeof value === 'object') return JSON.stringify(value)
  return String(value ?? '')
}

export function MoreInfo({ entityId, title }: { entityId: string; title?: string }) {
  const { t, i18n } = useTranslation('extended_dashboards')
  const state = useEntity(entityId)
  const busy = useBusy(entityId)
  const linkOpen = useLinkOpen()
  const lang = i18n.language
  const words: Words = (key) => (i18n.exists(key, { ns: 'extended_dashboards' }) ? t(key) : undefined)
  const described = describeState(entityId, state, words, lang)
  const rule = getSession()?.rules.get(entityId)
  const switchable = domainOf(entityId) === 'light' && !!rule?.controllable && !rule.readonly && state?.s !== 'unavailable' && !!state
  const lastChange = typeof state?.lc === 'number'
    ? new Intl.DateTimeFormat(lang, { dateStyle: 'medium', timeStyle: 'medium' }).format(new Date(state.lc * 1000))
    : null
  const attributes = Object.entries(state?.a ?? {}).filter(([key]) => !HIDDEN_ATTRIBUTES.has(key))
  const label = (key: string) => (i18n.exists(`dash.attr.${key}`, { ns: 'extended_dashboards' }) ? t(`dash.attr.${key}`) : key.replace(/_/g, ' '))

  return (
    <Sheet title={title || nameOf(entityId, state)} icon={defaultIcon(entityId, state)} size="mid">
      <div className="ed-more">
        <p className={`ed-more__state ed-tone--${described.tone}`} aria-live="polite">
          <span className="ed-more__value">{described.text}</span>
          {described.unit && <span className="ed-more__unit">{described.unit}</span>}
        </p>
        {switchable && (
          <div className="ed-more__control">
            <button
              type="button"
              className={`lx-btn ed-btn ${state.s === 'on' ? 'lx-btn--secondary' : 'lx-btn--primary'}${busy ? ' ed-busy' : ''}`}
              disabled={!linkOpen}
              onClick={() => void call(entityId, state.s === 'on' ? 'turn_off' : 'turn_on')}
            >
              <Icon name="power" size={18} />
              {state.s === 'on' ? t('dash.more.turn_off') : t('dash.more.turn_on')}
            </button>
            {!linkOpen && <span className="ed-more__hint">{t('dash.more.not_connected')}</span>}
          </div>
        )}
        <dl className="ed-defs">
          {lastChange && <><dt>{t('dash.more.last_changed')}</dt><dd>{lastChange}</dd></>}
          <dt>{t('dash.more.entity')}</dt><dd className="ed-mono">{entityId}</dd>
          {attributes.map(([key, value]) => (
            <React.Fragment key={key}>
              <dt>{label(key)}</dt>
              <dd>{attributeValue(value, lang, t('dash.common.yes'), t('dash.common.no'))}</dd>
            </React.Fragment>
          ))}
        </dl>
      </div>
    </Sheet>
  )
}
