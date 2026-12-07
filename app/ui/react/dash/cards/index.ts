// The built-in cards. One line per card type: add yours here.
//
//   import { weather } from './weather'
//   …
//   'weather': weather,
//
// A type missing here (and in a loaded card bundle) shows the "not available
// yet" placeholder.
import type { CardDefinition } from '../contract'
import { clock } from './clock'
import { entities } from './entities'
import { light } from './light'
import { room } from './room'
import { sensor } from './sensor'

export const builtinCards: Record<string, CardDefinition> = {
  clock,
  entities,
  light,
  room,
  sensor,
}
