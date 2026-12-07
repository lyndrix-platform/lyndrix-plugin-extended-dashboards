// State of the dialog layer: one toast, one confirm question, one sheet.
// Plain stores so `call()` and `openSheet()` work from anywhere without props;
// `ui/Overlays.tsx` draws them.
import * as React from 'react'
import { ValueStore } from './kv'
import { getSession, subscribeSession } from './session'

export type ToastTone = 'info' | 'ok' | 'error'
export interface Toast {
  id: number
  tone: ToastTone
  /** a key inside the `extended_dashboards` namespace, or already translated `text` */
  key?: string
  params?: Record<string, string | number>
  text?: string
  /** a quiet second line (e.g. the server's message for a code with no text of its own) */
  detail?: string
}

export interface ConfirmRequest {
  /** what is being switched, for the question */
  name: string
  resolve: (ok: boolean) => void
}

export type SheetContent = React.ReactNode | (() => React.ReactNode)
export interface OpenSheet { id: number; content: SheetContent }

const toastStore = new ValueStore<Toast | null>(null)
const confirmStore = new ValueStore<ConfirmRequest | null>(null)
const sheetStore = new ValueStore<OpenSheet | null>(null)

let counter = 0
let toastTimer: ReturnType<typeof setTimeout> | undefined
export const TOAST_MS = 5000

export function showToast(toast: Omit<Toast, 'id'>): void {
  clearTimeout(toastTimer)
  const id = ++counter
  toastStore.set({ ...toast, id })
  toastTimer = setTimeout(() => {
    if (toastStore.get()?.id === id) toastStore.set(null)
  }, TOAST_MS)
}

export function dismissToast(): void {
  clearTimeout(toastTimer)
  toastStore.set(null)
}

/** Ask "really?" in a dialog. Resolves true on confirm; false on cancel, Escape or a newer question. */
export function askConfirm(name: string): Promise<boolean> {
  confirmStore.get()?.resolve(false)
  return new Promise((resolve) => {
    const request: ConfirmRequest = {
      name,
      resolve: (ok) => {
        if (confirmStore.get() === request) confirmStore.set(null)
        resolve(ok)
      },
    }
    confirmStore.set(request)
  })
}

export function answerConfirm(ok: boolean): void {
  confirmStore.get()?.resolve(ok)
}

/** Open the one sheet (a new one replaces the old). A function is rendered as a component, so it may use hooks. */
export function openSheet(content: SheetContent): void {
  sheetStore.set({ id: ++counter, content })
}

export function closeSheet(): void {
  sheetStore.set(null)
}

/** The toast on screen right now (for tests and non-React callers). */
/** The sheet on screen right now (for tests and non-React callers). */
export const currentSheet = (): OpenSheet | null => sheetStore.get()
export const currentToast = (): Toast | null => toastStore.get()
export const useToast = (): Toast | null => React.useSyncExternalStore(toastStore.subscribe, toastStore.get)
export const useConfirm = (): ConfirmRequest | null => React.useSyncExternalStore(confirmStore.subscribe, confirmStore.get)
export const useSheet = (): OpenSheet | null => React.useSyncExternalStore(sheetStore.subscribe, sheetStore.get)

/** Close everything that floats (view change, unmount). */
export function resetOverlays(): void {
  closeSheet()
  dismissToast()
  answerConfirm(false)
}

// An open sheet, the more-info dialog or a confirm question keeps the configuration and rights of the moment it was
// opened. When the dashboard document is reloaded (a `reload` event; with a changed document the page builds a new
// session with new per-entity rules), they close, so no control outlives the right to use it. The signal is the
// session being replaced by another one of the same dashboard; a new dashboard or view is `resetOverlays`' business.
let lastSession = getSession()
subscribeSession(() => {
  const next = getSession()
  const prev = lastSession
  lastSession = next
  if (prev && next && prev !== next) {
    closeSheet()
    answerConfirm(false)
  }
})
