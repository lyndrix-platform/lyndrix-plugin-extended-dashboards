// A tiny custom element to try the element adapter in the preview (`?demo=element`).
// It is written the way a Home Assistant card is: `setConfig(config)`, a
// `states` property, and events on the element. Not part of the bundle.

interface State { s: string; a: Record<string, unknown> }

class DemoSensor extends HTMLElement {
  private config: { entity?: string; name?: string } = {}
  private current: Record<string, State> = {}

  setConfig(config: { entity?: string; name?: string }) {
    this.config = config
    this.render()
  }

  set states(value: Record<string, State>) {
    this.current = value
    this.render()
  }

  connectedCallback() {
    this.style.display = 'block'
    this.addEventListener('click', () => {
      this.dispatchEvent(new CustomEvent('hass-more-info', { detail: { entityId: this.config.entity }, bubbles: true, composed: true }))
    })
    this.render()
  }

  private render() {
    const state = this.config.entity ? this.current[this.config.entity] : undefined
    const unit = state?.a.unit_of_measurement
    this.innerHTML = `<div style="cursor:pointer;display:flex;flex-direction:column;gap:6px;height:100%;justify-content:space-between">
      <span style="color:var(--ed-muted)">element: ${this.config.name ?? this.config.entity ?? ''}</span>
      <span style="font-size:2em;font-weight:600">${state ? state.s : '–'}${unit ? ` <small>${unit}</small>` : ''}</span></div>`
  }
}

export function defineDemoElement(): void {
  if (!customElements.get('ed-demo-sensor')) customElements.define('ed-demo-sensor', DemoSensor)
}
