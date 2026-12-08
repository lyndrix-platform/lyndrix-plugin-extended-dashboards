// What a wall tablet shows while its address is not decided yet (is the old
// wall set up here?). Normally that takes a moment and nothing is drawn; when
// the server is not there it can take long, and then the page says that it is
// connecting and keeps trying, without the overview's chrome.
import React from 'react'
import { useTranslation } from 'react-i18next'
import { Icon } from '../icons'
import { useStyle } from './useStyle'

/** Nothing is shown for this long: a normal answer is faster, and a flash of "connecting" would be noise. */
const QUIET_MS = 600

export function KioskWait() {
  useStyle()
  const { t } = useTranslation('extended_dashboards')
  const [shown, setShown] = React.useState(false)
  React.useEffect(() => {
    const timer = setTimeout(() => setShown(true), QUIET_MS)
    return () => clearTimeout(timer)
  }, [])
  return (
    <div className="ed-root ed-root--grid ed-overview">
      {shown && (
        <div className="ed-state" role="status">
          <Icon name="progress" size={28} className="ed-spin" />
          <h2>{t('dash.link.connecting')}</h2>
          <p>{t('dash.page.keeps_trying')}</p>
        </div>
      )}
    </div>
  )
}
