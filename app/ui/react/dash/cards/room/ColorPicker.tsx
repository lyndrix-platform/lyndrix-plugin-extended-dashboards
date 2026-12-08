// The colour wheel and six presets. The wheel sends the colour a moment after
// the last movement (WHEEL_COMMIT_MS), never on every move; a preset sends at once.
import React from 'react'
import Wheel from '@uiw/react-color-wheel'
import { call, useBusy, useEntity } from '../../hostApi'
import { linkStore } from '../../store'
import { useWords } from '../../useWords'
import { PRESETS, WHEEL_COMMIT_MS, hsvToRgb, lampRgb, rgbToHsv } from './light'
import type { Rgb } from './light'

interface Hsv { h: number; s: number; v: number }

function WheelHandle({ style, color }: { style?: React.CSSProperties; color?: string }) {
  return (
    <div className="ed-roomwheel__handle" style={{ ...style, top: 0, left: 0 }}>
      <div style={{ background: color }} />
    </div>
  )
}

export function ColorPicker({ entity, editable }: { entity: string; editable: boolean }) {
  const { t } = useWords()
  const state = useEntity(entity)
  const busy = useBusy(entity)
  const current = lampRgb(state)
  const [draft, setDraft] = React.useState<Hsv | null>(null)
  const timer = React.useRef<number | undefined>(undefined)
  // Latest send; the answer of an older one (replaced by the queue in `call`) must not touch the draft.
  const seq = React.useRef(0)
  React.useEffect(() => () => window.clearTimeout(timer.current), [])
  // Whatever the lamp reports next replaces the finger's position, but not while the finger is still moving (a
  // commit is pending): the draft wins until the colour has been sent.
  const reported = current ? current.join(',') : 'white'
  React.useEffect(() => {
    if (timer.current === undefined) setDraft(null)
  }, [reported])

  const base: Hsv = current ? rgbToHsv(current[0], current[1], current[2]) : { h: 0, s: 0, v: 100 }
  const shown = { ...(draft ?? base), v: 100, a: 1 }
  // The finger's colour stays only while a state can still confirm it (open stream, request accepted).
  const send = (rgb: Rgb) => {
    const mine = ++seq.current
    void call(entity, 'turn_on', { rgb_color: rgb }).then((ok) => {
      if (mine !== seq.current) return
      if (!ok || linkStore.get().phase !== 'open') setDraft(null)
    })
  }
  return (
    <>
      <div className={`ed-roomwheel ed-live${editable ? '' : ' is-ro'}${busy ? ' ed-busy' : ''}`} role="img" aria-label={t('light.wheel')}>
        <Wheel
          width={232}
          height={232}
          color={shown}
          pointer={WheelHandle}
          onChange={(color) => {
            if (!editable) return
            setDraft({ h: color.hsva.h, s: color.hsva.s, v: 100 })
            window.clearTimeout(timer.current)
            const rgb = hsvToRgb(color.hsva.h, color.hsva.s, 100)
            timer.current = window.setTimeout(() => {
              timer.current = undefined
              send(rgb)
            }, WHEEL_COMMIT_MS)
          }}
        />
      </div>
      <div className="ed-roompresets">
        {PRESETS.map((preset) => (
          <button
            key={preset.label}
            type="button"
            className="ed-roompreset"
            style={{ background: `rgb(${preset.rgb.join(',')})` }}
            aria-label={t(preset.label)}
            disabled={!editable}
            onClick={() => {
              window.clearTimeout(timer.current)
              timer.current = undefined
              send(preset.rgb)
            }}
          />
        ))}
      </div>
    </>
  )
}
