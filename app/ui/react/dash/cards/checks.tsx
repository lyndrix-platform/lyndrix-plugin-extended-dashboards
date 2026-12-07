// `checks` — online state of servers and applications. The host requests the
// URLs; the browser only gets names and results (`useCardData`) and never
// knows an address.
import React from 'react'
import type { CardDefinition, CardProps } from '../contract'
import { num } from '../../lib/format'
import { isUnavailable } from '../format'
import { Icon } from '../icons'
import { useCardData, useEntity } from '../hostApi'
import { useWords } from '../useWords'
import { StaleMark } from './side/Stale'
import { downCount, resultAt, temperatureTone } from './side/status'
import type { CheckResult, ChecksData } from './side/status'
import schema from './schemas'

const REFRESH_MS = 30_000

interface Target { name: string; icon?: string; temperature?: string }

function Temperature({ entity }: { entity: string }) {
  const { lang } = useWords()
  const state = useEntity(entity)
  const value = isUnavailable(state) ? null : Number(state!.s)
  if (value === null || !Number.isFinite(value)) return null
  return (
    <span className={`ed-chk__temp ed-num ed-chk__temp--${temperatureTone(value)}`}>
      <Icon name="thermostat" size={16} />{num(value, lang, 0)}°
    </span>
  )
}

function Row({ target, result }: { target: Target; result: CheckResult | undefined }) {
  const { t } = useWords()
  const state = result === undefined ? 'wait' : result.ok ? 'up' : 'down'
  return (
    <li className={`ed-chk__row ed-chk__row--${state}`}>
      <i className={`ed-chk__dot ed-chk__dot--${state}`} aria-hidden="true" />
      <Icon name={target.icon || 'dns'} size={20} />
      <span className="ed-chk__t">
        <b className="ed-clip">{target.name}</b>
        <span className="ed-clip">{state === 'wait' ? t('admin.checking') : state === 'down' ? result!.detail ?? t('admin.offline') : t('admin.online')}</span>
      </span>
      {target.temperature && <Temperature entity={target.temperature} />}
    </li>
  )
}

function Group({ title, icon, targets, results }: { title: string; icon: string; targets: Target[]; results: CheckResult[] | undefined }) {
  if (targets.length === 0) return null
  return (
    <section className="ed-chk__group">
      <h4 className="ed-chk__gh"><Icon name={icon} size={16} /><span className="ed-clip">{title}</span></h4>
      <ul className="ed-chk__list">
        {targets.map((target, index) => <Row key={`${target.name}-${index}`} target={target} result={resultAt(results, index, target.name)} />)}
      </ul>
    </section>
  )
}

function Checks({ config }: CardProps) {
  const { t } = useWords()
  const nodes = (Array.isArray(config.nodes) ? config.nodes : []) as Target[]
  const apps = (Array.isArray(config.apps) ? config.apps : []) as Target[]
  const { data, fetchedAt, loading, available, error } = useCardData<ChecksData>(config.id, REFRESH_MS)
  const down = downCount(data)
  const title = config.name || t('dash.checks.title')
  return (
    <div className="ed-chk">
      <h3 className="ed-card__title ed-chk__h">
        <Icon name="dns" size={16} />
        <span className="ed-clip">{title}</span>
        {data && error && <StaleMark fetchedAt={fetchedAt} />}
        {data && nodes.length + apps.length > 0 && (
          <span className={`ed-chk__chip ed-chk__chip--${down ? 'down' : 'ok'}`}>
            <Icon name={down ? 'error' : 'check_circle'} size={16} />
            <span className="ed-clip">{down ? t('admin.down', { count: down }) : t('admin.all_up')}</span>
          </span>
        )}
      </h3>
      {!available ? (
        <div className="ed-sidequiet">{t('dash.side.unavailable')}</div>
      ) : !data && !loading && error ? (
        <div className="ed-sidequiet">{t('dash.side.failed')}</div>
      ) : nodes.length + apps.length === 0 ? (
        <div className="ed-sidequiet">{t('dash.checks.empty')}</div>
      ) : (
        <div className="ed-chk__groups">
          <Group title={t('admin.nodes')} icon="dns" targets={nodes} results={data?.nodes} />
          <Group title={t('admin.apps')} icon="apps" targets={apps} results={data?.apps} />
        </div>
      )}
    </div>
  )
}

export const checks: CardDefinition = {
  component: Checks,
  schema: schema('checks'),
  ownTitle: true,
  size: () => ({ columns: 6, rows: 5 }),
}
