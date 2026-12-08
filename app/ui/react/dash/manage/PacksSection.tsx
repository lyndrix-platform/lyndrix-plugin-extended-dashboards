// The card packages the host knows (`GET /cards` → `packs`): a read-only list under the sources, because
// both are places dashboards draw from. Nothing to configure here; a package is installed as a plugin.
import React from 'react'
import { useTranslation } from 'react-i18next'
import { dashApi } from '../api'
import type { PackInfo } from '../types'
import { useRemote } from './hooks'
import { MIcon } from './icons'
import { LoadError } from './ui'

const BADGE: Record<PackInfo['state'], string> = {
  active: 'ed-mg-badge ed-mg-badge--ok',
  leaving: 'ed-mg-badge',
  missing: 'ed-mg-badge ed-mg-badge--bad',
  refused: 'ed-mg-badge ed-mg-badge--bad',
}

function PackRow({ pack }: { pack: PackInfo }) {
  const { t } = useTranslation('extended_dashboards')
  return (
    <li className="lx-card ed-mg-pack">
      <header className="ed-mg-source__head">
        <span className="ed-mg-source__ic"><MIcon name="database" size={20} /></span>
        <h4 className="ed-mg-source__name ed-mono">{pack.plugin ?? t('dash.manage.packs.unknown_plugin')}</h4>
        {pack.version && <span className="ed-mg-badge">{t('dash.manage.packs.version')} {pack.version}</span>}
        <span className={BADGE[pack.state] ?? 'ed-mg-badge'}>{t(`dash.manage.packs.state_${pack.state}`, { defaultValue: pack.state })}</span>
      </header>
      <dl className="ed-mg-facts ed-mg-facts--tight">
        <dt>{t('dash.manage.packs.types')}</dt>
        <dd>{pack.types.length ? pack.types.map((type, i) => <React.Fragment key={type}>{i > 0 && ' '}<code>{type}</code></React.Fragment>) : <span className="ed-mg-quiet">{t('dash.manage.packs.no_types')}</span>}</dd>
        {pack.problems.length > 0 && (
          <>
            <dt>{t('dash.manage.packs.problems')}</dt>
            <dd>
              <ul className="ed-mg-plain">
                {pack.problems.map((problem, i) => (
                  <li key={i} className="ed-mg-bad"><code>{problem.code}</code> <span className="ed-mg-quiet">{problem.message}</span></li>
                ))}
              </ul>
            </dd>
          </>
        )}
      </dl>
    </li>
  )
}

export function PacksSection() {
  const { t } = useTranslation('extended_dashboards')
  const remote = useRemote(async () => (await dashApi.cards()).packs ?? [], 'card-packs')
  const packs = remote.data
  return (
    <section className="ed-mg-packs" aria-labelledby="ed-mg-packs-title">
      <h3 id="ed-mg-packs-title" className="ed-mg-packs__title">{t('dash.manage.packs.title')}</h3>
      <p className="ed-mg-quiet">{t('dash.manage.packs.lead')}</p>
      {!packs ? (
        remote.error ? <LoadError error={remote.error} starting={remote.starting} onRetry={remote.reload} /> : <div className="ed-skel__card ed-mg-skel__source" aria-hidden="true" />
      ) : packs.length === 0 ? (
        <p className="ed-mg-quiet" role="status">{t('dash.manage.packs.empty')}</p>
      ) : (
        <ul className={`ed-mg-sourcelist${remote.loading ? ' ed-busy' : ''}`}>
          {packs.map((pack, i) => <PackRow key={`${pack.plugin ?? 'none'}-${i}`} pack={pack} />)}
        </ul>
      )}
    </section>
  )
}
