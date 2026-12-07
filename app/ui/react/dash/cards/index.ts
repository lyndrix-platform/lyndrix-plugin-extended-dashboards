// The built-in cards. One line per card type: add yours here.
//
//   import { weather } from './weather'
//   …
//   'weather': weather,
//
// A type missing here (and in a loaded card bundle) shows the "not available
// yet" placeholder.
import type { CardDefinition } from '../contract'
import { calendar } from './calendar'
import { checks } from './checks'
import { clock } from './clock'
import { entities } from './entities'
import { jarvis } from './jarvis'
import { light } from './light'
import { pipeline } from './pipeline'
import { sensor } from './sensor'
import { tasks } from './tasks'
import { timer } from './timer'

export const builtinCards: Record<string, CardDefinition> = {
  calendar,
  checks,
  clock,
  entities,
  jarvis,
  light,
  pipeline,
  sensor,
  tasks,
  timer,
}
