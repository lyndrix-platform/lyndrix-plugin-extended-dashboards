// Icons: the wall's lucide subset (lib/icons.tsx) plus the few glyphs the new
// runtime needs on top. Names are Material-Symbol names, as in dashboard files.
import React from 'react'
import { Activity, ArrowLeft, CircleHelp, CloudOff, Eye, KeyRound, LayoutDashboard, Link2Off, LockOpen, Puzzle, TriangleAlert } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { Icon as BaseIcon } from '../lib/icons'

const EXTRA: Record<string, LucideIcon> = {
  arrow_back: ArrowLeft,
  visibility: Eye,
  cloud_off: CloudOff,
  help: CircleHelp,
  extension: Puzzle,
  dashboard: LayoutDashboard,
  key: KeyRound,
  lock_open: LockOpen,
  link_off: Link2Off,
  report: TriangleAlert,
  monitoring: Activity,
}

/** One icon by Material-Symbol name; an unknown name draws a neutral dot. */
export function Icon({ name, size = 20, className }: { name: string; size?: number; className?: string }) {
  const Glyph = EXTRA[name]
  if (Glyph) return <Glyph size={size} strokeWidth={1.9} className={className} aria-hidden="true" focusable="false" />
  return <BaseIcon name={name} size={size} className={className} />
}
