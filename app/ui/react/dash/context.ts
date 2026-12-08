// What the layouts and card chrome share about the open dashboard.
import * as React from 'react'
import type { DashboardApi } from './contract'
import type { ConnectorAccess } from './types'

export type Skin = 'grid' | 'stage'

export interface DashboardContextValue {
  api: DashboardApi
  /** the caller may switch in this view */
  canControl: boolean
  skin: Skin
  /** access per connector from the dashboard document; the stream's `connectors` override it while it is open */
  connectors: ConnectorAccess[]
}

export const DashboardContext = React.createContext<DashboardContextValue | null>(null)

export function useDashboardContext(): DashboardContextValue {
  const value = React.useContext(DashboardContext)
  if (!value) throw new Error('a card was rendered outside a dashboard')
  return value
}
