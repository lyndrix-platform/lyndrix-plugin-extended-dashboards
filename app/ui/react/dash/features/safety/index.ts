// The `safety` feature (smoke detectors, open windows and doors). Cards import
// the badge and the hooks from here.
export { Safety, SmokeBadge } from './Safety'
export { useFireActive, useFiring, useOpenings, useSafety, useSmokeLevel } from './hooks'
export { detectorLevel, problemActive, worstLevel } from './logic'
export type { Opening, SafetyConfig, SmokeDetector, SmokeLevel } from './logic'
