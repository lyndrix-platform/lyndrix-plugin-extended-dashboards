// Preview host: stands in for the Lyndrix shell. It provides the globals the
// plugin bundle expects (React, react-i18next, i18next), the shell's tokens
// and classes (shell.css), a sidebar whose links change the URL the way the
// shell's router does (pushState, no popstate), loads the plugin's own locale
// files, then loads the real bundle and mounts its PluginApp.
//
// Query: ?lang=de|en  ?theme=light|dark  ?kiosk=1  ?client=<id>
//   no dashboard/overview/new address → the old wall (?legacy=1 is added)
//   ?dashboard=<id>[&view=<id>]  ?overview=1  ?manage=1  → the new runtime
//   A custom-element card and a card that throws are variants of the preview's card package
//   (dev/demo_pack.py: POST /dev/pack/variant?name=element|throw, then ?dashboard=demo-pack).
//   ?nonav=1  hides the Navigation API (tests the click fallback)
import React from 'react'
import * as ReactDOMClient from 'react-dom/client'
import i18n from 'i18next'
import type { Resource } from 'i18next'
import * as ReactI18next from 'react-i18next'

const w = window as unknown as Record<string, unknown>
const params = new URLSearchParams(location.search)
const lang = params.get('lang') === 'en' ? 'en' : 'de'

if (params.get('nonav') === '1') Object.defineProperty(window, 'navigation', { value: undefined })

// "/" without a query is the old wall, as before the new runtime existed.
if (!['dashboard', 'overview', 'legacy', 'new', 'manage'].some((key) => params.has(key))) {
  params.set('legacy', '1')
  history.replaceState(history.state, '', `${location.pathname}?${params}`)
}

async function boot() {
  const resources: Resource = {}
  for (const locale of ['en', lang]) {
    resources[locale] = { extended_dashboards: await (await fetch(`/locales/${locale}.json`)).json() }
  }
  await i18n.use(ReactI18next.initReactI18next).init({
    lng: lang, fallbackLng: 'en', resources, interpolation: { escapeValue: false },
  })
  document.documentElement.lang = lang
  document.documentElement.dataset.theme = params.get('theme') === 'light' ? 'light' : 'dark'
  w.__lyndrix_react = React
  w.__lyndrix_react_dom_client = ReactDOMClient
  w.__lyndrix_react_i18next = ReactI18next
  w.__lyndrix_i18n = i18n
  localStorage.setItem('lyndrix_token', 'preview')

  // Sidebar links: change the URL like a router does, without a popstate event.
  document.querySelectorAll<HTMLAnchorElement>('.dev-nav a').forEach((link) => {
    link.addEventListener('click', (event) => {
      event.preventDefault()
      history.pushState({}, '', link.getAttribute('href')!)
    })
  })

  await new Promise<void>((resolve, reject) => {
    const script = document.createElement('script')
    // The version query is kept on purpose: the bundle derives the management chunk's address from this one.
    script.src = '/ui_bundle.js?v=preview'
    script.onload = () => resolve()
    script.onerror = () => reject(new Error('ui_bundle.js not found — run `npm run build`'))
    document.head.appendChild(script)
  })

  const plugin = w.__lyndrix_plugin_lyndrix_plugin_extended_dashboards as { PluginApp: React.ComponentType }
  ReactDOMClient.createRoot(document.getElementById('root')!).render(<plugin.PluginApp />)
}

boot().catch((err) => {
  document.body.textContent = String(err)
})
