// Second build: the management UI (documents, editor, sources, access) as its
// own IIFE `app/ui/static/ui_manage.js`, loaded on demand by the main bundle
// (app/ui/react/dash/entry/loader.tsx). Same externals, globals and target as
// vite.ui.config.ts.
//
// What the main bundle already contains is not bundled again: the imports of
// `manage/` that reach into the runtime (`../api`, `../location`, `../uiState`,
// `../ui/Sheet` …) are replaced by the shims in `dash/manage-shims/`, which read
// the objects the main bundle publishes (`dash/entry/expose.ts`).
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { resolve } from 'path'

const shim = (name: string) => resolve(__dirname, 'app/ui/react/dash/manage-shims', name)

export default defineConfig({
  plugins: [react({ jsxRuntime: 'classic' })],
  resolve: {
    alias: [
      { find: 'react/jsx-runtime', replacement: resolve(__dirname, 'app/ui/react/lib/jsx-runtime.ts') },
      { find: /^\.\.\/api$/, replacement: shim('api.ts') },
      { find: /^\.\.\/errors$/, replacement: shim('errors.ts') },
      { find: /^\.\.\/icons$/, replacement: shim('icons.ts') },
      { find: /^\.\.\/kv$/, replacement: shim('kv.ts') },
      { find: /^\.\.\/location$/, replacement: shim('location.ts') },
      { find: /^\.\.\/pages\/useStyle$/, replacement: shim('useStyle.ts') },
      { find: /^\.\.\/ui\/Overlays$/, replacement: shim('Overlays.ts') },
      { find: /^\.\.\/ui\/Sheet$/, replacement: shim('Sheet.ts') },
      { find: /^\.\.\/ui\/useDialog$/, replacement: shim('useDialog.ts') },
      { find: /^\.\.\/uiState$/, replacement: shim('uiState.ts') },
    ],
  },
  build: {
    target: 'es2020',
    lib: {
      entry: resolve(__dirname, 'app/ui/react/dash/manage/chunk.ts'),
      name: '__lyndrix_edash_manage_chunk',
      formats: ['iife'],
      fileName: () => 'ui_manage.js',
    },
    outDir: 'app/ui/static',
    // The main build writes ui_bundle.js into the same folder; neither build empties it.
    emptyOutDir: false,
    rollupOptions: {
      external: ['react', 'react-dom', 'react-dom/client', 'react-i18next', 'i18next', '@lyndrix/ui'],
      output: {
        globals: {
          react: '__lyndrix_react',
          'react-dom': '__lyndrix_react',
          'react-dom/client': '__lyndrix_react_dom_client',
          'react-i18next': '__lyndrix_react_i18next',
          i18next: '__lyndrix_i18n',
          '@lyndrix/ui': '__lyndrix_ui',
        },
      },
    },
  },
})
