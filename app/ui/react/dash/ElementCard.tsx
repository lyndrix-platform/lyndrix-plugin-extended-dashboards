// Adapter for card definitions with `element`: a custom element that knows
// nothing about React. The host creates it, calls `setConfig(config)`, keeps
// its `states` property current (only this card's entities, at most once per
// animation frame) and turns its events into host calls.
import React from 'react'
import { call } from './actions'
import { ELEMENT_EVENTS, buildStates, mapElementEvent } from './elementBridge'
import type { HostCommand } from './elementBridge'
import { navigate, openMore, toast } from './hostApi'
import { entityStore } from './store'
import type { CardConfig } from './types'

function run(command: HostCommand): void {
  switch (command.kind) {
    case 'more-info': return openMore(command.entityId)
    case 'call': return void call(command.entity, command.action, command.data)
    case 'navigate': return navigate(command.path)
    case 'toast': return toast(command.text)
  }
}

interface ElementHost extends HTMLElement {
  setConfig?: (config: CardConfig) => void
  states?: unknown
  readonly?: boolean
}

export function ElementCard({ element, config, entityIds, readonly }: {
  element: string
  config: CardConfig
  entityIds: readonly string[]
  readonly: boolean
}) {
  const box = React.useRef<HTMLDivElement>(null)
  const node = React.useRef<ElementHost | null>(null)
  const key = entityIds.join('\n')

  // Create the element once per tag name.
  React.useLayoutEffect(() => {
    const host = box.current
    if (!host) return
    if (!customElements.get(element)) throw new Error(`custom element <${element}> is not defined`)
    const el = document.createElement(element) as ElementHost
    node.current = el
    const onEvent = (event: Event) => {
      const command = mapElementEvent(event.type, (event as CustomEvent).detail)
      if (command) run(command)
    }
    for (const name of ELEMENT_EVENTS) el.addEventListener(name, onEvent)
    host.appendChild(el)
    return () => {
      for (const name of ELEMENT_EVENTS) el.removeEventListener(name, onEvent)
      el.remove()
      node.current = null
    }
  }, [element])

  React.useLayoutEffect(() => {
    const el = node.current
    if (!el) return
    el.readonly = readonly
    el.setConfig?.(config)
  }, [config, readonly, element])

  // `states`: now, and once per frame after any of the card's entities change.
  React.useLayoutEffect(() => {
    const el = node.current
    if (!el) return
    const ids = key ? key.split('\n') : []
    const push = () => {
      el.states = buildStates(ids, entityStore.get)
    }
    push()
    let frame = 0
    const schedule = () => {
      if (frame) return
      frame = requestAnimationFrame(() => {
        frame = 0
        push()
      })
    }
    const offs = ids.map((id) => entityStore.subscribe(id, schedule))
    return () => {
      offs.forEach((off) => off())
      if (frame) cancelAnimationFrame(frame)
    }
  }, [key, element])

  return <div ref={box} className="ed-element" />
}
