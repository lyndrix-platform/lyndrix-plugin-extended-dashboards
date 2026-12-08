// `clock` — time and date of a header. Bare (no frame), local time.
import React from 'react'
import { clockText, dayMonthText, weekdayText } from '../../lib/format'
import type { CardDefinition } from '../contract'
import { useTicking } from '../ticker'
import { useWords } from '../useWords'
import schema from './schemas'

function Clock() {
  const { lang } = useWords()
  const time = useTicking(() => clockText(new Date(), lang))
  const weekday = useTicking(() => weekdayText(new Date(), lang))
  const date = useTicking(() => dayMonthText(new Date(), lang))
  return (
    <div className="ed-clock">
      <span className="ed-clock__time ed-num">{time}</span>
      <span className="ed-clock__date"><b>{weekday}</b>{date}</span>
    </div>
  )
}

export const clock: CardDefinition = { component: Clock, schema: schema('clock'), chrome: false, size: () => ({ columns: 3, rows: 1 }) }
