import * as React from 'react'
import css from '../dash.css?inline'

const STYLE_ID = 'ed-style'

/** Inject the stylesheet once, like the wall does with wall.css. */
export function useStyle(): void {
  React.useLayoutEffect(() => {
    if (document.getElementById(STYLE_ID)) return
    const style = document.createElement('style')
    style.id = STYLE_ID
    style.textContent = css
    document.head.appendChild(style)
  }, [])
}
