// `notices` — the newest notice sent by an automation as a chip, with the count
// of the others; with the `safety` feature a warning chip for open windows and
// doors beside it. The notice chip opens the list, the warning the house sheet.
import React from 'react'
import { minutesSince } from '../../lib/format'
import { toastError } from '../actions'
import type { CardDefinition, CardProps } from '../contract'
import { nameOf } from '../format'
import { closeSheet, dismissNotice, openSheet, serverNow, useNotices } from '../hostApi'
import { Icon } from '../icons'
import { useEntity } from '../store'
import { useTicking } from '../ticker'
import type { NoticeItem } from '../types'
import { Sheet } from '../ui/Sheet'
import { useWords } from '../useWords'
import { useOpenings, useSafety } from '../features/safety'
import { openHouse } from './header/house'
import { Lines } from './header/rows'
import schema from './schemas'

/** The tone a level gives a chip or a row. */
export const NOTICE_TONE: Record<NoticeItem['level'], string> = { info: '', ok: 'ok', warn: 'warn', alert: 'down' }

function NoticeRow({ notice }: { notice: NoticeItem }) {
  const { t } = useWords()
  const minutes = useTicking(() => minutesSince(notice.created_at, serverNow()) ?? 0)
  const age = minutes < 1 ? t('sensor.just_now') : minutes < 90 ? t('sensor.minutes_ago', { count: minutes }) : t('sensor.hours_ago', { count: Math.round(minutes / 60) })
  const tone = NOTICE_TONE[notice.level]
  // A caller without the write permission gets the API's own refusal as a toast.
  const dismiss = () => void dismissNotice(notice.id).catch(toastError)
  return (
    <div className={`ed-hdr-row${tone ? ` ed-hdr-row--${tone}` : ''}`}>
      <Icon name={notice.icon} size={22} />
      <Lines title={notice.text} value={age} />
      <button type="button" className="ed-iconbtn ed-notices__x" aria-label={t('notices.dismiss', { text: notice.text })} onClick={dismiss}>
        <Icon name="close" size={18} />
      </button>
    </div>
  )
}

function NoticesSheet() {
  const { t } = useWords()
  const notices = useNotices()
  // The list is gone when the last notice is.
  React.useEffect(() => {
    if (!notices.length) closeSheet()
  }, [notices.length])
  return (
    <Sheet title={t('notices.title')} icon="notifications" size="mid">
      <div className="ed-sec">{notices.map((notice) => <NoticeRow key={notice.id} notice={notice} />)}</div>
    </Sheet>
  )
}

function OpenChip({ features, compact }: { features: Record<string, unknown>; compact: boolean }) {
  const { t } = useWords()
  const safety = useSafety(features)
  const open = useOpenings(features)
  const first = useEntity(open[0])
  if (!open.length) return null
  const opening = safety?.openings.find((o) => o.entity === open[0])
  const text = open.length === 1 ? t('header.one_open', { name: opening?.name ?? nameOf(open[0], first) }) : t('header.many_open', { count: open.length })
  // Both chips at once: the window chip shrinks to its count, the notice keeps its words.
  return (
    <button type="button" className="ed-notices__chip ed-notices__chip--warn ed-live" onClick={openHouse} aria-label={text}>
      <Icon name="door_open" size={18} />
      {/* The words give way to the count when the header strip is tight (data-fit, header.css). */}
      {!compact && <span className="ed-clip ed-num ed-open__text" data-fit-min="90">{text}</span>}
      <span className="ed-clip ed-num ed-open__count">{open.length}</span>
    </button>
  )
}

function Notices({ dashboard }: CardProps) {
  const { t } = useWords()
  const notices = useNotices()
  const open = useOpenings(dashboard.features)
  const newest = notices[0]
  if (!open.length && !newest) return null
  const tone = newest ? NOTICE_TONE[newest.level] : ''
  return (
    <div className="ed-notices">
      <OpenChip features={dashboard.features} compact={open.length > 0 && !!newest} />
      {newest && (
        <button
          type="button"
          className={`ed-notices__chip ed-notices__note${tone ? ` ed-notices__chip--${tone}` : ''}`}
          aria-label={notices.length > 1 ? t('dash.notices.open_many', { text: newest.text, count: notices.length - 1 }) : newest.text}
          onClick={() => openSheet(() => <NoticesSheet />)}
        >
          <Icon name={newest.icon} size={18} />
          <span className="ed-clip" data-fit-min="64">{newest.text}</span>
          {notices.length > 1 && <b className="ed-notices__n ed-num">+{notices.length - 1}</b>}
        </button>
      )}
    </div>
  )
}

export const notices: CardDefinition = { component: Notices, schema: schema('notices'), chrome: false, size: () => ({ columns: 3, rows: 1 }) }
