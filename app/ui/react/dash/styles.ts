// Every stylesheet of the dashboard runtime, concatenated in this order and
// injected once (pages/useStyle.ts). One line per file: a card group adds its
// own `cards/<group>.css` here instead of growing dash.css.
import base from './dash.css?inline'
import header from './cards/header.css?inline'
import room from './cards/room.css?inline'
import house from './cards/house.css?inline'
import side from './cards/side.css?inline'
import pin from './cards/pin.css?inline'
import entry from './entry/entry.css?inline'

export const styles: string = [base, header, room, house, side, pin, entry].join('\n')
