// Hooks over the `safety` block of `dashboard.features`. Cards that want to
// show the house's smoke state or its open windows import these (and
// `SmokeBadge`) from `dash/features/safety`.
import * as React from 'react'
import { useEntities } from '../../store'
import { checkOpenings, firingKey, openIds, readSafety, smokeIds, smokeLevel } from './logic'
import type { Opening, OpeningsCheck, SafetyConfig, SmokeDetector, SmokeLevel } from './logic'

type Features = Record<string, unknown>

const NONE: never[] = []

/** The feature's configuration, null while the dashboard has no `safety` block. */
export function useSafety(features: Features): SafetyConfig | null {
  return React.useMemo(() => readSafety(features), [features])
}

/** Worst state over all detectors: `fire`, `problem`, `ok`, or `none` without detectors. */
export function useSmokeLevel(features: Features): SmokeLevel {
  const smoke: readonly SmokeDetector[] = useSafety(features)?.smoke ?? NONE
  return useEntities(smokeIds(smoke), (get) => smokeLevel(smoke, get))
}

/** The detectors reporting smoke right now ("id@lc|…"); empty when none does. */
export function useFiring(features: Features): string {
  const smoke: readonly SmokeDetector[] = useSafety(features)?.smoke ?? NONE
  return useEntities(smoke.map((d) => d.entity), (get) => firingKey(smoke, get))
}

/** Is any detector reporting smoke? (Keeps the night view away.) */
export const useFireActive = (features: Features): boolean => useFiring(features) !== ''

/** Entity ids of the configured windows and doors that are open. */
export function useOpenings(features: Features): string[] {
  const openings: readonly Opening[] = useSafety(features)?.openings ?? NONE
  return useEntities(openings.map((o) => o.entity), (get) => openIds(openings, get))
}

/** Open and not-known (unavailable, unknown, missing) windows and doors; both lists live. */
export function useOpeningsCheck(features: Features): OpeningsCheck {
  const openings: readonly Opening[] = useSafety(features)?.openings ?? NONE
  return useEntities(openings.map((o) => o.entity), (get) => checkOpenings(openings, get))
}
