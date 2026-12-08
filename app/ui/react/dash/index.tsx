// The root component of the plugin page, exported to the shell as `PluginApp`.
//
//   ?legacy=1                      the old wall, untouched
//   ?dashboard=<id>[&view=<id>]    a dashboard (add &kiosk=1 for no chrome, fullscreen)
//   ?overview=1                    the list of dashboards
//   ?manage=1[&tab=|&doc=|&new=1]  documents, sources and access (needs the manage right); the UI is the
//                                  second file ui_manage.js, loaded on demand (entry/loader.tsx)
//   (nothing)                      the list, or the dashboard itself when the caller sees exactly one
//   ?kiosk=1 naming no page        the old wall where it is set up (the address the wall tablets were given
//                                  before there were dashboards); otherwise like (nothing)
import React from 'react'
import PluginApp from '../PluginApp'
import { installHostApi } from './hostApi'
import { isBareKiosk, navigateSearch, needsList, patchSearch, resolveAddress, useSearch } from './location'
import { ManageLoader } from './entry/loader'
import { DashboardPage } from './pages/DashboardPage'
import { KioskWait } from './pages/KioskWait'
import { Overview } from './pages/Overview'
import { registerFromWindow } from './registry'
import { useDashboardList, useLegacyWall } from './useDashboard'

installHostApi(registerFromWindow)

export default function Root() {
  const search = useSearch()
  const wantsList = needsList(search)
  const { state: list, retry } = useDashboardList(wantsList)
  // While the list is not there, or failed, nothing can be decided: the overview shows that state.
  // Asked only for a bare kiosk address; null while the answer is open (then nothing is decided either).
  const legacyWall = useLegacyWall(isBareKiosk(search))
  const address = resolveAddress(search, list.phase === 'ready' ? list.items : null, legacyWall)

  React.useEffect(() => {
    // Exactly one dashboard: open it, and write that into the address without a new history entry.
    if (address.kind === 'redirect') navigateSearch(patchSearch(search, { dashboard: address.id }), 'replace')
  }, [address, search])

  if (address.kind === 'legacy') return <PluginApp />
  if (address.kind === 'manage') return <ManageLoader view={address.view} />
  if (address.kind === 'dashboard') return <DashboardPage key={address.id} id={address.id} viewParam={address.view} kiosk={address.kind === 'dashboard' && address.kiosk} />
  // The old-wall question is open: a wall tablet waits, and never flashes a page it is not going to stay on.
  if (legacyWall === null) return <KioskWait />
  return <Overview list={address.kind === 'redirect' ? { phase: 'loading', items: null } : list} retry={retry} />
}
