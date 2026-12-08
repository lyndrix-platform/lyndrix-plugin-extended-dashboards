// Dashboard features: behaviour that is not a card (docs/dashboard-format.md,
// "Features"). One line per feature: add yours here.
//
//   import { Night } from './night'
//   …
//   night: Night,
//
// A feature present in the document and registered here is rendered once per
// page by `FeatureLayer`, inside the layout's overlay layer (so it scales with
// the stage and may cover it). A feature that only supplies data to cards
// (e.g. `guests` for the `quick` card) needs no entry: cards read
// `dashboard.features`.
import type * as React from 'react'
import type { FeatureProps } from '../contract'
import { Night } from './night/Night'
import { Safety } from './safety'

export const builtinFeatures: Record<string, React.ComponentType<FeatureProps>> = {
  // later entries paint above earlier ones: the smoke alarm covers the night view
  night: Night,
  safety: Safety,
}
