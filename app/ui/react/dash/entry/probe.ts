// Does the caller manage dashboards? Asked once per page load with the
// cheapest management route (GET /documents?kind=dashboard); the answer is cached.
import * as React from 'react'
import { DashApiError, dashApi } from '../api'

export type ManageAccess = 'yes' | 'no' | 'unknown'

let cached: Promise<ManageAccess> | null = null

/** `no` only for a clear 403; trouble reaching the server is `unknown` and is asked again next time. */
export function probeManage(): Promise<ManageAccess> {
  if (!cached) {
    cached = dashApi.documents({ kind: 'dashboard' }).then(
      (): ManageAccess => 'yes',
      (err): ManageAccess => {
        const denied = err instanceof DashApiError && (err.status === 403 || err.status === 401)
        if (!denied) cached = null
        return denied ? 'no' : 'unknown'
      },
    )
  }
  return cached
}

/** `null` until known. */
export function useManageAccess(): ManageAccess | null {
  const [value, setValue] = React.useState<ManageAccess | null>(null)
  React.useEffect(() => {
    let alive = true
    void probeManage().then((answer) => alive && setValue(answer))
    return () => {
      alive = false
    }
  }, [])
  return value
}

/** Show the entry "Verwalten"? Only with a clear yes. */
export const useCanManage = (): boolean => useManageAccess() === 'yes'
