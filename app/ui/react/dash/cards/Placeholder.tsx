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
