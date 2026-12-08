// What the main bundle shares with the management chunk. One object on one
// global (`window.__lyndrix_edash_shared`); the chunk reads it through the shims
// in `../manage-shims/`, one per module it would otherwise bundle a copy of.
//
// Singletons (the API client and its error class, the location store with its
// navigation guard, the toast/sheet/confirm stores) MUST come from here: a
// second copy would have its own listeners and the two halves would not hear
// each other. Components and icons are shared to keep the chunk small.
import { DashApiError, TOKEN_KEY, dashApi, setUnauthorizedHandler } from '../api'
import { errorKey, errorTextKey } from '../errors'
import { Icon } from '../icons'
import { ValueStore } from '../kv'
import { isPlainClick, manageSearch, navigatePath, navigateSearch, setNavigationGuard } from '../location'
import { useStyle } from '../pages/useStyle'
import { Overlays } from '../ui/Overlays'
import { Section, Sheet } from '../ui/Sheet'
import { useDialog } from '../ui/useDialog'
import { closeSheet, openSheet, resetOverlays, showToast } from '../uiState'

export const SHARED_GLOBAL = '__lyndrix_edash_shared'

export const shared = {
  api: { dashApi, DashApiError, TOKEN_KEY, setUnauthorizedHandler },
  errors: { errorKey, errorTextKey },
  icons: { Icon },
  kv: { ValueStore },
  location: { isPlainClick, manageSearch, navigatePath, navigateSearch, setNavigationGuard },
  style: { useStyle },
  overlays: { Overlays },
  sheet: { Section, Sheet },
  dialog: { useDialog },
  uiState: { closeSheet, openSheet, resetOverlays, showToast },
}

export type Shared = typeof shared

/** Publish the object (idempotent); the loader does it right before the chunk's script is added. */
export function installShared(): void {
  ;(window as unknown as Record<string, unknown>)[SHARED_GLOBAL] = shared
}
