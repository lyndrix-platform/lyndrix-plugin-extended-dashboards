// Pure rule of the stage's background: which time of day its colours show.
// No React, no stores, so it is testable.

export type AuraPhase = 'day' | 'evening' | 'night'

/** Without a house mode the clock decides. */
export function phaseByClock(hour: number): AuraPhase {
  if (hour >= 6 && hour < 17) return 'day'
  if (hour >= 17 && hour < 22) return 'evening'
  return 'night'
}

// A mode option's icon tells the time of day it stands for, whatever the
// options are called.
const PHASE_OF_ICON: Record<string, AuraPhase> = {
  light_mode: 'day', wb_twilight: 'evening', bedtime: 'night', king_bed: 'night', nights_stay: 'night',
}

export interface AuraInputs {
  /** state of the house-mode select, and the icon of the option it stands on */
  optionIcon: string | undefined
  /** toggle helpers of the `mode-select` card with the ids `day`, `evening`, `night`, `sleeping` */
  on: { day: boolean; evening: boolean; night: boolean; sleeping: boolean }
  hour: number
}

/** The select's option first, then the helpers, then the clock. */
export function auraPhase({ optionIcon, on, hour }: AuraInputs): AuraPhase {
  return (optionIcon && PHASE_OF_ICON[optionIcon]) || (on.sleeping || on.night ? 'night' : on.evening ? 'evening' : on.day ? 'day' : phaseByClock(hour))
}
