// The quiet marker of a card whose last refresh failed: the data on screen is
// from `fetchedAt`. Nothing blinks, nothing is red.
import React from 'react'
import { Icon } from '../../icons'
import { useWords } from '../../useWords'

export function StaleMark({ fetchedAt }: { fetchedAt: number | null }) {
  const { t, lang } = useWords()
  const time = fetchedAt ? new Intl.DateTimeFormat(lang, { hour: 'numeric', minute: '2-digit' }).format(new Date(fetchedAt * 1000)) : null
  return (
    <span className="ed-stalemark ed-num" role="status" title={t('dash.side.stale_hint')}>
      <Icon name="cloud_off" size={14} />
      {time ? t('dash.side.stale', { time }) : t('dash.side.stale_unknown')}
    </span>
  )
}
