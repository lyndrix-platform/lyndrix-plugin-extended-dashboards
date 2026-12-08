// The card contract: types only. See README.md in this folder.
import type * as React from 'react'
import type { CardConfig, JSONSchema } from './types'

/** What a card gets. `dashboard` is the same object for every card of the page. */
export interface CardProps {
  /** the card's configuration: common keys plus the fields of its schema (entities already qualified) */
  config: CardConfig
  dashboard: DashboardApi
  /** effective: the card's, view's or dashboard's `readonly`, or the caller may not switch in this view */
  readonly: boolean
}

export interface DashboardApi {
  id: string
  title: string
  view: { id: string; title: string }
  views: { id: string; title: string }[]
  /** switch to another view of this dashboard */
  setView(id: string): void
  layout: { type: 'grid' | 'stage'; width?: number; height?: number }
  /** may the caller switch in the current view */
  canControl: boolean
  /** may the caller run dashboard features (the "away" sequence) */
  featureControl: boolean
  /** the features of the document by name (night, safety, away, guests) */
  features: Record<string, unknown>
  /** all cards of the current view (header, cards, side), optionally only one type; e.g. `quick` finds the `room` cards */
  cards(type?: string): CardConfig[]
}

/**
 * One card type. Exactly one of `component` and `element`.
 *
 * `schema` is the same schema as the card's entry in `app/cards.json`; it is
 * the single source of the card's entities (`x-entity`). `chrome: false` opts
 * out of the host's frame (surface, padding, title row): the card is drawn
 * bare, e.g. header chips. `ownTitle: true` says the card draws `config.name`
 * itself, so the host adds no title row.
 */
export interface CardDefinition {
  component?: React.ComponentType<CardProps>
  /** name of a custom element; the host calls `setConfig(config)` and sets the property `states` */
  element?: string
  schema: JSONSchema
  /** extra attributes the card needs on its entities (the server forwards them) */
  attributes?: string[]
  /** default footprint on the 12-column grid (row = 56 px); fallback 3 × 2 */
  size?: (config: CardConfig) => { columns: number; rows: number }
  chrome?: boolean
  ownTitle?: boolean
  /**
   * Share of the spare height in a stacked region of the stage (the side
   * column): 0 keeps the card's natural height, a number is its flex weight.
   * Default 1. Ignored in the 12-column `cards` region and in the grid layout.
   */
  grow?: number
}

/** What a dashboard feature (night, safety, away, guests) gets: its block of the document. */
export interface FeatureProps {
  config: Record<string, unknown>
  dashboard: DashboardApi
}
