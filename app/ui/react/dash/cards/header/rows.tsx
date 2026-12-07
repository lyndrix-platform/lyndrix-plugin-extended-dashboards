// Pieces the house sheet and the notices sheet share: a list row with a name
// above and a state below, and "seit 14:20".
import React from 'react'
import { clockTime } from '../../../lib/format'
import { useWords } from '../../useWords'

/** "seit 14:20", or "seit Mo., 14:20" when it was not today. */
export function useSince(epochSeconds: number | null | undefined): string | null {
  const { t, lang } = useWords()
  if (!epochSeconds) return null
  const date = new Date(epochSeconds * 1000)
  const today = new Date().toDateString() === date.toDateString()
  const when = today ? clockTime(date, lang) : new Intl.DateTimeFormat(lang, { weekday: 'short', hour: '2-digit', minute: '2-digit' }).format(date)
  return t('house.since', { when })
}

/** Name above, state below: a row that never cuts a name to make room. */
export function Lines({ title, value }: { title: string; value?: string }) {
  return (
    <div className="ed-hdr-row__t">
      <b className="ed-clip">{title}</b>
      {value && <span className="ed-hdr-row__v ed-clip">{value}</span>}
    </div>
  )
}

export type RowTone = '' | 'ok' | 'warn' | 'down'
