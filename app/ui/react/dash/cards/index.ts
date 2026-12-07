// The built-in cards. One line per card type: add yours here.
//
//   import { weather } from './weather'
//   …
//   'weather': weather,
//
// A type missing here (and in a loaded card bundle) shows the "not available
// yet" placeholder.
import type { CardDefinition } from '../contract'
import { allLights } from './all-lights'
import { calendar } from './calendar'
import { checks } from './checks'
import { clock } from './clock'
import { covers } from './covers'
import { devices } from './devices'
import { energy } from './energy'
import { entities } from './entities'
import { jarvis } from './jarvis'
import { light } from './light'
import { modeSelect } from './mode-select'
import { notices } from './notices'
import { people } from './people'
import { room } from './room'
import { sensor } from './sensor'
import { weather } from './weather'
import { media } from './media'
import { quick } from './quick'
import { sensor } from './sensor'
import { vacuum } from './vacuum'

export const builtinCards: Record<string, CardDefinition> = {
  'all-lights': allLights,
import { pipeline } from './pipeline'
import { sensor } from './sensor'
import { tasks } from './tasks'
import { timer } from './timer'

export const builtinCards: Record<string, CardDefinition> = {
  calendar,
  checks,
  clock,
  covers,
  devices,
  energy,
  entities,
  jarvis,
  light,
  'mode-select': modeSelect,
  notices,
  people,
  room,
  sensor,
  weather,
  media,
  quick,
  sensor,
  vacuum,
  pipeline,
  sensor,
  tasks,
  timer,
}
