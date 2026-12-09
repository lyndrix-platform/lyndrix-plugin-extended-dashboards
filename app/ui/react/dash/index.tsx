// The root component of the plugin page, exported to the shell as `PluginApp`.
//
//   ?dashboard=<id>[&view=<id>]    a dashboard (add &kiosk=1 for no chrome, fullscreen)
//   ?overview=1                    the list of dashboards
//   ?manage=1[&tab=|&doc=|&new=1]  documents, sources and access (needs the manage right); the UI is the
//                                  second file ui_manage.js, loaded on demand (entry/loader.tsx)
//   (nothing)                      the list, or the dashboard itself when the caller sees exactly one
//   ?kiosk=1[&client=<tablet>]     like (nothing), and what opens from there is a kiosk: the address of a wall
//                                  tablet. Both keys survive the redirect and the overview's links.
import React from 'react'
import { installHostApi } from './hostApi'
import { isKiosk, navigateSearch, needsList, dashboardSearch, resolveAddress, useSearch } from './location'
import { ManageLoader } from './entry/loader'
import { DashboardPage } from './pages/DashboardPage'
import { Overview } from './pages/Overview'
import { registerFromWindow } from './registry'
import { useDashboardList } from './useDashboard'

installHostApi(registerFromWindow)

export default function Root() {
  const search = useSearch()
  // While the list is not there, or failed, nothing can be decided: the overview shows that state.
  const { state: list, retry } = useDashboardList(needsList(search), { kiosk: isKiosk(search) })
  const address = resolveAddress(search, list.phase === 'ready' ? list.items : null)

  React.useEffect(() => {
    // Exactly one dashboard: open it, and write that into the address without a new history entry.
    if (address.kind === 'redirect') navigateSearch(dashboardSearch(address.id, search), 'replace')
  }, [address, search])

  if (address.kind === 'manage') return <ManageLoader view={address.view} />
  if (address.kind === 'dashboard') return <DashboardPage key={address.id} id={address.id} viewParam={address.view} kiosk={address.kiosk} />
  return <Overview list={address.kind === 'redirect' ? { phase: 'loading', items: null } : list} retry={retry} />
}
