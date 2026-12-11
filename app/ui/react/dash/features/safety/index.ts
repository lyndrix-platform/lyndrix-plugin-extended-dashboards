// The `safety` feature (smoke detectors, open windows and doors). Cards import
// the badge and the hooks from here.
export { Safety, SmokeBadge } from './Safety'
export { useFireActive, useFiring, useOpenings, useOpeningsCheck, useSafety, useSmokeLevel } from './hooks'
export { checkOpenings, detectorLevel, detectorRow, openingState, problemActive, worstLevel } from './logic'
export type { DetectorRow, Opening, OpeningState, OpeningsCheck, SafetyConfig, SmokeDetector, SmokeLevel } from './logic'
