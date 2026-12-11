// The `night` feature: a black screen with an amber clock while it is night,
// and Fully's screen dimming. Touch and motion wake the page for a while; smoke
// always does.
import React from 'react'
import { elevation } from '../../../lib/elevation'
import { dayMonthText, clockText, num, weekdayText } from '../../../lib/format'
import { dimScreen, onMotion, restoreScreen } from '../../../lib/fully'
import { useJarvis } from '../../../lib/jarvis'
import { weatherIcon } from '../../../lib/icons'
import type { FeatureProps } from '../../contract'
import { domainOf, isUnavailable } from '../../format'
import { Icon } from '../../icons'
import { useEntity } from '../../store'
import { useTicking } from '../../ticker'
import { useSheet } from '../../uiState'
import { useWords } from '../../useWords'
import { useFireActive } from '../safety'
import { jarvisLine, nightActive, readNight } from './logic'
import type { NightConfig, NightValueConfig } from './logic'

function NightValue({ value }: { value: NightValueConfig }) {
  const { t, lang } = useWords()
  const state = useEntity(value.entity)
  if (isUnavailable(state)) return null
  let shown: string
  let icon = value.icon
  if (domainOf(value.entity) === 'weather') {
    const temperature = num(state!.a.temperature, lang)
    shown = `${temperature !== null ? `${temperature}° ` : ''}${t(`weather.${state!.s}`, { defaultValue: state!.s })}`
    if (value.icon === 'info') icon = weatherIcon(state!.s)
  } else if (state!.a.device_class === 'timestamp') {
    const date = new Date(state!.s)
    shown = Number.isNaN(date.getTime())
      ? state!.s
      : new Intl.DateTimeFormat(lang, { weekday: 'short', hour: '2-digit', minute: '2-digit' }).format(date)
  } else {
    const number = num(state!.s, lang, 0)
    const unit = typeof state!.a.unit_of_measurement === 'string' ? ` ${state!.a.unit_of_measurement}` : ''
    shown = number !== null && unit ? `${number}${unit}` : state!.s
  }
  return (
    <span>
      <Icon name={icon} size={24} />
      {value.label ? `${value.label} ${shown}` : shown}
    </span>
  )
}

/**
 * Jarvis keeps listening behind the night view (the `jarvis` card's runner lives
 * as long as the card is mounted, and the night layer covers the cards without
 * unmounting them); this line says whether it does.
 */
function JarvisLine() {
  const { t } = useWords()
  const { live, key } = jarvisLine(useJarvis())
  return <span><i className={`ed-night__dot${live ? ' ed-night__dot--on' : ''}`} />{t(key)}</span>
}

/** Black screen, amber clock, at most three values. A tap anywhere wakes the dashboard. */
function NightView({ config, onWake, jarvis }: { config: NightConfig; onWake: () => void; jarvis: boolean }) {
  const { t, lang } = useWords()
  const time = useTicking(() => clockText(new Date(), lang))
  const day = useTicking(() => new Date().toDateString())
  const now = new Date(day)
  // The screen stays on all night: move the block a few pixels every minute so nothing burns in.
  const minute = useTicking(() => new Date().getMinutes())
  const shift = { transform: `translate(${((minute * 7) % 25) - 12}px, ${((minute * 5) % 17) - 8}px)` }
  return (
    <button type="button" className="ed-night" onClick={onWake} aria-label={t('night.wake')} data-autofocus>
      <div className="ed-night__c" style={shift}>
        <div className="ed-night__hh ed-num">{time}</div>
        <div className="ed-night__dd">{weekdayText(now, lang)} · {dayMonthText(now, lang)}</div>
        {config.values.length > 0 && (
          <div className="ed-night__mid ed-num">
            {config.values.map((value) => <NightValue key={value.entity} value={value} />)}
          </div>
        )}
      </div>
      <div className="ed-night__foot">
        {jarvis && <JarvisLine />}
        <span>{t('night.hint')}</span>
      </div>
    </button>
  )
}

/**
 * Where the night view may cover: the stage (in its own box), or any page that
 * is fullscreen or a kiosk. A grid page inside the shell is never covered.
 */
function useCoversHere(probe: React.RefObject<HTMLElement>): boolean {
  const [covers, setCovers] = React.useState(false)
  React.useLayoutEffect(() => {
    const el = probe.current
    const root = el?.closest('.ed-root')
    if (!el || !root) return
    const read = () => setCovers(el.closest('.ed-stage') !== null || root.classList.contains('ed-root--full'))
    read()
    const watch = new MutationObserver(read)
    watch.observe(root, { attributes: true, attributeFilter: ['class'] })
    return () => watch.disconnect()
  }, [probe])
  return covers
}

export function Night({ dashboard }: FeatureProps) {
  const config = React.useMemo(() => readNight(dashboard.features), [dashboard.features])
  const probe = React.useRef<HTMLSpanElement>(null)
  const covers = useCoversHere(probe)
  // The house mode is the select of the view's `mode-select` card.
  const modeSelect = dashboard.cards('mode-select').find((card) => typeof card.entity === 'string')?.entity as string | undefined
  const helper = useEntity(config?.modeEntity)
  const house = useEntity(config?.systemModes.length ? modeSelect : null)
  const clock = useTicking(() => (config ? Math.floor(Date.now() / 60000) : 0))
  const night = React.useMemo(
    () => (config ? nightActive(config, { helper: helper?.s, houseMode: house?.s, now: new Date() }) : false),
    // `clock` moves the time window on once a minute
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [config, helper?.s, house?.s, clock],
  )
  const fire = useFireActive(dashboard.features)
  const sheet = useSheet()
  const [awakeUntil, setAwakeUntil] = React.useState(0)
  const awake = useTicking(() => Date.now() < awakeUntil)
  const wakeMs = (config?.wakeSeconds ?? 30) * 1000
  const wake = React.useCallback(() => setAwakeUntil(Date.now() + wakeMs), [wakeMs])
  // An approval, and the question it may bring, is never covered: the night view waits until it is over.
  const approval = React.useSyncExternalStore(elevation.view.subscribe, elevation.view.get)
  const approving = approval.pending || approval.until !== null
  const active = covers && night && !approving
  // Smoke wakes the screen: the alarm is never drawn on a dimmed night view.
  const show = active && !awake && sheet === null && !fire

  // The tap that wakes the screen must not reach the page underneath: the night layer goes away on pointerdown,
  // and the click that follows would land on whatever tile lies below the finger. So a transparent shield stays in
  // place until that pointer is released (and the click that follows has passed). Keyboard wake needs none.
  const showing = React.useRef(show)
  showing.current = show
  const [shield, setShield] = React.useState(false)

  // While it is night, every touch keeps the page awake a little longer, and
  // Fully's motion detection wakes it without a touch.
  React.useEffect(() => {
    if (!active) return
    const unbind = onMotion(wake)
    const onDown = () => {
      if (showing.current) setShield(true)
      wake()
    }
    window.addEventListener('pointerdown', onDown, true)
    return () => {
      unbind()
      window.removeEventListener('pointerdown', onDown, true)
    }
  }, [active, wake])

  React.useEffect(() => {
    if (!shield) return
    let later: number | undefined
    const end = () => setShield(false)
    // After the release, a short grace for the click that follows it (it goes to the shield, not to a tile).
    const onUp = () => {
      window.clearTimeout(later)
      later = window.setTimeout(end, 400)
    }
    window.addEventListener('pointerup', onUp, true)
    window.addEventListener('pointercancel', end, true)
    // A release that never arrives must not leave the page covered.
    const lost = window.setTimeout(end, 5000)
    return () => {
      window.removeEventListener('pointerup', onUp, true)
      window.removeEventListener('pointercancel', end, true)
      window.clearTimeout(later)
      window.clearTimeout(lost)
    }
  }, [shield])

  const brightness = config?.brightness ?? 2
  React.useEffect(() => {
    if (!show) return
    dimScreen(brightness)
    return restoreScreen
  }, [show, brightness])

  // The page behind takes no focus and no taps while the night view covers it.
  React.useEffect(() => {
    if (!show) return
    const root = probe.current?.closest('.ed-root')
    const pages = root ? [...root.querySelectorAll<HTMLElement>('[data-ed-page]')] : []
    const was = pages.map((el) => el.inert)
    pages.forEach((el) => { el.inert = true })
    return () => pages.forEach((el, i) => { el.inert = was[i] })
  }, [show])

  return (
    <>
      <span ref={probe} hidden />
      {!show && shield && <div className="ed-night-layer ed-night-layer--shield" aria-hidden="true" data-testid="night-shield" />}
      {show && config && <NightLayer config={config} onWake={wake} jarvis={dashboard.cards('jarvis').length + dashboard.cards('pin').length > 0} />}
    </>
  )
}

function NightLayer({ config, onWake, jarvis }: { config: NightConfig; onWake: () => void; jarvis: boolean }) {
  const ref = React.useRef<HTMLDivElement>(null)
  React.useEffect(() => ref.current?.querySelector<HTMLElement>('[data-autofocus]')?.focus({ preventScroll: true }), [])
  return (
    <div ref={ref} className="ed-night-layer">
      <NightView config={config} onWake={onWake} jarvis={jarvis} />
    </div>
  )
}
