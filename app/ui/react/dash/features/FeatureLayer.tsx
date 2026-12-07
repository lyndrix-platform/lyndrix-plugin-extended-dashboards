// Renders the registered features of the open dashboard, each in its own
// error boundary: a broken feature must never take the page down.
import React from 'react'
import { useDashboardContext } from '../context'
import { builtinFeatures } from './index'

class Quiet extends React.Component<{ name: string; children: React.ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  componentDidCatch(error: Error) {
    console.error(`extended-dashboards: feature "${this.props.name}" failed`, error)
  }
  render() {
    return this.state.failed ? null : this.props.children
  }
}

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)

export function FeatureLayer() {
  const ctx = useDashboardContext()
  const features = ctx.api.features
  return (
    <>
      {Object.entries(builtinFeatures).map(([name, Feature]) => {
        const config = features[name]
        if (!isRecord(config)) return null
        return (
          <Quiet key={name} name={name}>
            <Feature config={config} dashboard={ctx.api} />
          </Quiet>
        )
      })}
    </>
  )
}
