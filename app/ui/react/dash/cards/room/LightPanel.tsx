// The light panel of the popup: dimmer (or colour wheel), white temperature swatches.
import React from 'react'
import { Icon } from '../../icons'
import { brightnessPercent, isUnavailable } from '../../format'
import { call, canDo, useBusy, useEntity } from '../../hostApi'
import { linkStore } from '../../store'
import { useWords } from '../../useWords'
import { ColorPicker } from './ColorPicker'
import { TEMPERATURES, dimmerCommit, keyStep, lampKelvin, lampRgb, lampStatus, lightCaps, pctFromTrack, swatchActive } from './light'

function Dimmer({ entity, label, editable, fill }: { entity: string; label: string; editable: boolean; fill: string | null }) {
  const state = useEntity(entity)
  const busy = useBusy(entity)
  const dead = isUnavailable(state)
  const on = state?.s === 'on'
  const [drag, setDrag] = React.useState<number | null>(null)
  const track = React.useRef<HTMLDivElement>(null)
  const shown = drag ?? (on ? brightnessPercent(state) ?? 100 : 0)
  // True from pointer down to release: a gesture in progress survives incoming states (the draft wins until
  // release); after the release the usual settle applies (next state, request failure or 4 s).
  const gesture = React.useRef(false)
  const settle = React.useRef<number | undefined>(undefined)
  const seq = React.useRef(0)
  React.useEffect(() => () => window.clearTimeout(settle.current), [])
  // A new state from the host ends the draft: the track shows what the lamp reports.
  React.useEffect(() => {
    if (!gesture.current) setDrag(null)
  }, [state])

  const fromPointer = (event: React.PointerEvent) => pctFromTrack(event.clientY, track.current!.getBoundingClientRect())
  const commit = (pct: number) => {
    const { action, data } = dimmerCommit(pct)
    // The track keeps the finger's value until the lamp reports (or the request fails, or 4 s pass).
    // With no open stream nothing will report: go back to the last known value at once.
    // Only the latest commit settles the draft: an older one may have been replaced in the queue of `call`.
    const mine = ++seq.current
    window.clearTimeout(settle.current)
    void call(entity, action, data).then((ok) => {
      if (mine !== seq.current) return
      settle.current = window.setTimeout(() => setDrag(null), ok && linkStore.get().phase === 'open' ? 4000 : 0)
    })
  }
  const onKey = (event: React.KeyboardEvent) => {
    const step = keyStep(event.key)
    if (!step || !editable) return
    event.preventDefault()
    const next = Math.min(100, Math.max(0, shown + step))
    setDrag(next) // the next key press steps from here, not from the old state
    commit(next)
  }
  return (
    <div
      ref={track}
      className={`ed-roomdim ed-live${on || drag !== null ? '' : ' is-off'}${editable ? '' : ' is-ro'}${fill ? ' is-rgb' : ''}${busy ? ' ed-busy' : ''}`}
      // A coloured lamp fills the slider in its own colour.
      style={fill ? ({ '--ed-room-fill': fill } as React.CSSProperties) : undefined}
      role="slider"
      tabIndex={editable ? 0 : -1}
      aria-label={label}
      aria-orientation="vertical"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={shown}
      aria-disabled={!editable}
      onKeyDown={onKey}
      onPointerDown={(event) => {
        if (!editable) return
        event.currentTarget.setPointerCapture(event.pointerId)
        gesture.current = true
        window.clearTimeout(settle.current)
        setDrag(fromPointer(event))
      }}
      onPointerMove={(event) => drag !== null && setDrag(fromPointer(event))}
      onPointerUp={(event) => {
        gesture.current = false
        if (drag === null) return
        commit(fromPointer(event))
      }}
      onPointerCancel={() => {
        gesture.current = false
        setDrag(null)
      }}
    >
      <div className="ed-roomdim__fill" style={{ transform: `scaleY(${shown / 100})` }} />
      <div className="ed-roomdim__val ed-num">{dead ? '–' : `${shown} %`}</div>
    </div>
  )
}

function WhiteSwatches({ entity, editable }: { entity: string; editable: boolean }) {
  const { t } = useWords()
  const kelvin = lampKelvin(useEntity(entity))
  return (
    <div className="ed-roomsw">
      {TEMPERATURES.map((item) => (
        <button
          key={item.kelvin}
          type="button"
          className={`ed-roomswatch${swatchActive(kelvin, item.kelvin) ? ' is-on' : ''}`}
          style={{ background: item.color }}
          aria-label={t(item.label)}
          aria-pressed={swatchActive(kelvin, item.kelvin)}
          disabled={!editable}
          onClick={() => void call(entity, 'turn_on', { color_temp_kelvin: item.kelvin })}
        />
      ))}
    </div>
  )
}

export function LightPanel({ entity, title, onBack, backLabel, readonly }: {
  entity: string
  title: string
  onBack: (() => void) | null
  backLabel: string
  readonly: boolean
}) {
  const { t } = useWords()
  const state = useEntity(entity)
  const dead = isUnavailable(state)
  const on = state?.s === 'on'
  const editable = !readonly && !dead && canDo(entity, 'turn_on')
  const caps = lightCaps(state)
  const [view, setView] = React.useState<'dim' | 'color'>('dim')
  React.useEffect(() => setView('dim'), [entity])
  const rgb = lampRgb(state)
  const glow = rgb ? `rgb(${rgb.join(',')})` : null
  const status = lampStatus(state, dead)
  const colorView = caps.color && view === 'color'
  return (
    <div className={`ed-roompanel ed-roomlp${on ? ' is-lit' : ''}`} style={glow ? ({ '--ed-room-glow': glow } as React.CSSProperties) : undefined}>
      <div className="ed-roompanel__title">
        <div className="ed-clip">
          <b className="ed-clip">{title}</b>
          <span className="ed-num ed-live">
            {glow && <i className="ed-roomcdot" style={{ background: glow }} />}
            {t(status.key, { kelvin: status.kelvin })}
          </span>
        </div>
        {onBack ? (
          <button type="button" className="ed-roomseg__b" onClick={onBack}>{backLabel}</button>
        ) : (
          <Icon name="lightbulb" size={26} />
        )}
      </div>
      {caps.color && (
        <div className="ed-roomseg ed-roomseg--fill" role="tablist">
          {(['dim', 'color'] as const).map((key) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={view === key}
              className={`ed-roomseg__b${view === key ? ' is-on' : ''}`}
              onClick={() => setView(key)}
            >
              {t(key === 'dim' ? 'light.tab_dim' : 'light.tab_color')}
            </button>
          ))}
        </div>
      )}
      {colorView ? (
        <ColorPicker entity={entity} editable={editable} />
      ) : (
        <Dimmer entity={entity} label={`${title}: ${t('light.tab_dim')}`} editable={editable} fill={glow} />
      )}
      {caps.temp && <WhiteSwatches entity={entity} editable={editable} />}
    </div>
  )
}
