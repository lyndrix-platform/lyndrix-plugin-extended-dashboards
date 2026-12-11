// The built-in cards. One line per card type: add yours here.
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
import { media } from './media'
import { modeSelect } from './mode-select'
import { notices } from './notices'
import { people } from './people'
import { pin } from './pin'
import { pipeline } from './pipeline'
import { quick } from './quick'
import { room } from './room'
import { sensor } from './sensor'
import { tasks } from './tasks'
import { timer } from './timer'
import { vacuum } from './vacuum'
import { weather } from './weather'

export const builtinCards: Record<string, CardDefinition> = {
  'all-lights': allLights,
  calendar,
  checks,
  clock,
  covers,
  devices,
  energy,
  entities,
  jarvis,
  light,
  media,
  'mode-select': modeSelect,
  notices,
  people,
  pin,
  pipeline,
  quick,
  room,
  sensor,
  tasks,
  timer,
  vacuum,
  weather,
}
