// Every stylesheet of the dashboard runtime, concatenated in this order and
// injected once (pages/useStyle.ts). One line per file: a card group adds its
// own `cards/<group>.css` here instead of growing dash.css.
import base from './dash.css?inline'
import side from './cards/side.css?inline'

export const styles: string = [base, side].join('\n')
