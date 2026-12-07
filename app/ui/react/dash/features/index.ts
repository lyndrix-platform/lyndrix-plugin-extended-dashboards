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

export const builtinFeatures: Record<string, React.ComponentType<FeatureProps>> = {}
