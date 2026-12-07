// A link to another query string of the plugin page (the loader's way back).
import React from 'react'
import { isPlainClick, navigateSearch } from '../location'

export function SearchLink({ search, className, children }: { search: string; className?: string; children: React.ReactNode }) {
  return (
    <a
      className={className}
      href={search}
      onClick={(event) => {
        if (!isPlainClick(event)) return
        event.preventDefault()
        navigateSearch(search)
      }}
    >
      {children}
    </a>
  )
}
