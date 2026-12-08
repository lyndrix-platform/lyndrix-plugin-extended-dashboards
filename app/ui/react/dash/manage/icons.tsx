// Icons of the management pages: the runtime's own set (`../icons`) plus the
// few glyphs only these pages need, so the shared icon files stay untouched.
import React from 'react'
import {
  ArrowLeft, Check, ChevronRight, CircleCheck, CircleX, Columns2, Database, ExternalLink, Eye, FilePlus, FileText, Folder, GitBranch,
  History, Info, KeyRound, Lock, LoaderCircle, Package, Pencil, Plus, RefreshCw, RotateCcw, Save, Search, ShieldAlert, ShieldCheck, Trash2,
  TriangleAlert, Users, X,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { Icon as RuntimeIcon } from '../icons'

const OWN: Record<string, LucideIcon> = {
  arrow_back: ArrowLeft,
  check: Check,
  check_circle: CircleCheck,
  chevron_right: ChevronRight,
  close: X,
  compare: Columns2,
  database: Database,
  delete: Trash2,
  description: FileText,
  edit: Pencil,
  error_shape: CircleX,
  folder: Folder,
  git: GitBranch,
  history: History,
  info: Info,
  key: KeyRound,
  lock: Lock,
  new_file: FilePlus,
  open: ExternalLink,
  package: Package,
  plus: Plus,
  preview: Eye,
  progress: LoaderCircle,
  restore: RotateCcw,
  save: Save,
  search: Search,
  shield: ShieldCheck,
  shield_alert: ShieldAlert,
  sync: RefreshCw,
  users: Users,
  warning_shape: TriangleAlert,
}

export function MIcon({ name, size = 18, className }: { name: string; size?: number; className?: string }) {
  const Glyph = OWN[name]
  if (Glyph) return <Glyph size={size} strokeWidth={1.9} className={className} aria-hidden="true" focusable="false" />
  return <RuntimeIcon name={name} size={size} className={className} />
}
