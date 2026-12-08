// Entry point for the plugin UI bundle.
// Built as an IIFE by vite.ui.config.ts; the shell's PluginHost reads
// window.__lyndrix_plugin_<safe id> after loading the script.
//
// `PluginApp` is the dashboard runtime's root (dash/index.tsx); it shows the
// old wall (components/, PluginApp.tsx) for `?legacy=1`.
import Root from './dash'

// URL: /apps/lyndrix-plugin-extended_dashboards/dashboards
;(window as unknown as Record<string, unknown>)['__lyndrix_plugin_lyndrix_plugin_extended_dashboards'] = {
  PluginApp: Root,
  pluginRoutes: [{ path: '/dashboards', label: 'Dashboards', icon: 'dashboard', sidebar_visible: false }],
}
