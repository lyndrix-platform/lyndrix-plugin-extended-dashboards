// The management stylesheet: injected once, when the chunk's page first renders.
// The runtime's own styles (`pages/useStyle`) are injected by the main bundle.
import * as React from 'react'
import css from './manage.css?inline'

const STYLE_ID = 'ed-manage-style'

export function useManageStyle(): void {
  React.useLayoutEffect(() => {
    if (document.getElementById(STYLE_ID)) return
    const style = document.createElement('style')
    style.id = STYLE_ID
    style.textContent = css
    document.head.appendChild(style)
  }, [])
}
