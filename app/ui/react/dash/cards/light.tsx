// `light` — one lamp: switch, brightness, busy and read-only states.
// Brightness is sent when the slider is released, not on every move.
import React from 'react'
import { Icon } from '../icons'
import type { CardDefinition, CardProps } from '../contract'
import { brightnessPercent, isUnavailable, nameOf, supportsBrightness } from '../format'
import { call, openMore, useBusy, useEntity } from '../hostApi'
import { useWords } from '../useWords'
import schema, { attributesOf } from './schemas'

function Light({ config, readonly }: CardProps) {
  const id = String(config.entity)
  const state = useEntity(id)
  const busy = useBusy(id)
  const { t } = useWords()
  const slider = React.useRef<HTMLInputElement>(null)
  const [draft, setDraft] = React.useState<number | null>(null)

  const on = state?.s === 'on'
  const down = isUnavailable(state)
  const percent = brightnessPercent(state)
  const name = String(config.name ?? nameOf(id, state))
  const icon = typeof config.icon === 'string' && config.icon ? config.icon : 'lightbulb'
  const disabled = readonly || down
  const lamp = Array.isArray(state?.a.rgb_color) && state.a.rgb_color.length === 3 ? `rgb(${state.a.rgb_color.join(',')})` : undefined

  // A finger on the slider survives incoming states: the draft wins until release.
  const gesture = React.useRef(false)
  // A new state from the host ends the draft (the slider shows what the lamp reports).
  React.useEffect(() => {
    if (!gesture.current) setDraft(null)
  }, [state])
  // Without an open stream no state follows the action: when the busy marker
  // ends (4 s at the latest) the slider goes back to what the lamp last reported.
  React.useEffect(() => {
    if (!busy && !gesture.current) setDraft(null)
  }, [busy])

  // Commit on release: the native `change` event fires once per gesture, `input` on every move.
  const showSlider = supportsBrightness(state)
  const seq = React.useRef(0)
  React.useEffect(() => {
    const el = slider.current
    if (!el) return
    const commit = async () => {
      const value = Number(el.value)
      const mine = ++seq.current
      const ok = await call(id, 'turn_on', { brightness_pct: value })
      // A replaced intent (a newer value is queued in `call`) answers false too: only the latest one counts.
      if (!ok && mine === seq.current) setDraft(null)
    }
    el.addEventListener('change', commit)
    return () => el.removeEventListener('change', commit)
  }, [id, showSlider])

  let status: string
  if (!state) status = '–'
  else if (down) status = t('dash.state.unavailable')
  else if (!on) status = t('dash.state.off')
  else status = percent !== null ? `${t('dash.state.on')} · ${draft ?? percent} %` : t('dash.state.on')

  return (
    <div className={`ed-light${on ? ' is-on' : ''}${busy ? ' ed-busy' : ''}`} style={lamp ? ({ '--ed-lamp': lamp } as React.CSSProperties) : undefined}>
      <button
        type="button"
        className="ed-light__ic"
        aria-pressed={on}
        aria-label={t('dash.light.toggle', { name })}
        disabled={disabled || busy}
        onClick={() => void call(id, on ? 'turn_off' : 'turn_on')}
      >
        <Icon name={icon} size={22} />
      </button>
      <button type="button" className="ed-tap ed-light__title" onClick={() => openMore(id, config.name)} aria-label={t('dash.light.open', { name })}>
        <span className="ed-light__name ed-clip">{name}</span>
        <span className="ed-light__st ed-clip">
          {status}
          {readonly && <Icon name="lock" size={13} />}
        </span>
      </button>
      {showSlider && (
        <input
          ref={slider}
          type="range"
          className="ed-range"
          min={1}
          max={100}
          step={1}
          value={draft ?? percent ?? 1}
          disabled={disabled || !on}
          aria-label={t('dash.light.brightness', { name })}
          aria-valuetext={`${draft ?? percent ?? 0} %`}
          onPointerDown={() => { gesture.current = true }}
          onPointerUp={() => { gesture.current = false }}
          onPointerCancel={() => { gesture.current = false }}
          onChange={(event) => setDraft(Number(event.target.value))}
        />
      )}
    </div>
  )
}

export const light: CardDefinition = {
  component: Light,
  schema: schema('light'),
  attributes: attributesOf('light'),
  ownTitle: true,
  size: () => ({ columns: 3, rows: 2 }),
}
