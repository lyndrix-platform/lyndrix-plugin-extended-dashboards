// What an unknown card type shows: an intentional, calm "not here yet" tile.
import React from 'react'
import { useTranslation } from 'react-i18next'
import { Icon } from '../icons'

export function Placeholder({ type }: { type: string }) {
  const { t } = useTranslation('extended_dashboards')
  return (
    <div className="ed-notice ed-notice--soon">
      <Icon name="extension" size={22} />
      <p className="ed-notice__line">{t('dash.card.soon')}</p>
      <p className="ed-notice__more"><span className="ed-mono">{type}</span></p>
    </div>
  )
}

/** A card of a card package that has no definition yet: still loading, did not load, or the package lacks the type. */
export function PackPlaceholder({ type, plugin, status }: { type: string; plugin: string; status: 'loading' | 'failed' | 'lacks' }) {
  const { t } = useTranslation('extended_dashboards')
  if (status === 'loading') {
    return <div className="ed-skel__card ed-packload" role="status" aria-busy="true" aria-label={t('dash.card.pack_loading', { type })} />
  }
  return (
    <div className="ed-notice ed-notice--soon" role="status">
      <Icon name={status === 'failed' ? 'cloud_off' : 'extension'} size={22} />
      <p className="ed-notice__line">{t(status === 'failed' ? 'dash.card.pack_failed' : 'dash.card.pack_lacks')}</p>
      <p className="ed-notice__more">{t(status === 'failed' ? 'dash.card.pack_failed_more' : 'dash.card.pack_lacks_more', { type, plugin })}</p>
    </div>
  )
}
