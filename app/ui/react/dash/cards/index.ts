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
import { modeSelect } from './mode-select'
import { notices } from './notices'
import { people } from './people'
import { room } from './room'
import { sensor } from './sensor'
import { weather } from './weather'

export const builtinCards: Record<string, CardDefinition> = {
  clock,
  entities,
  light,
  'mode-select': modeSelect,
  notices,
  people,
  room,
  sensor,
  weather,
}
