# Dashboard runtime (frontend)

Entry: `index.tsx` (`Root`, exported as the plugin's `PluginApp`). Addresses:
`?dashboard=<id>[&view=<id>]` a dashboard, otherwise the
list (`GET /dashboards`; exactly one entry opens it unless `?overview=1`),
`?kiosk=1` no chrome (kept, like `client`, by the redirect and the list's links). Navigation uses `pushState` and `location.ts`; nothing
global is patched.

## Layout of the folder

| path | role |
|---|---|
| `types.ts`, `api.ts`, `errors.ts` | wire types, fetch client (`DashApiError`), error code to text key |
| `sse.ts`, `stream.ts`, `feeds.ts` | pure SSE parser, view stream with backoff/watchdog, timers/notices polling |
| `cards/pin.tsx`, `cards/pin/`, `../lib/elevation.ts` | the `pin` card: status and flows, and the approval messages on the Jarvis socket |
| `kv.ts`, `store.ts`, `session.ts`, `uiState.ts` | stores (entities by qualified id, link, busy, toasts, confirm, sheet) |
| `actions.ts`, `cardData.ts` | `call()` and card data |
| `contract.ts`, `registry.ts`, `CardHost.tsx`, `ElementCard.tsx` | card contract, registry, host frame, custom-element adapter |
| `hostApi.ts` | the host API (module exports and `window.__lyndrix_dashboard`) |
| `entry/` | the main bundle's side of the management UI: `loader.tsx` (loads `ui_manage.js`), `chunkUrl.ts`, `expose.ts`, `probe.ts`, `EditButton.tsx`, `entry.css` |
| `manage/` | the management UI itself (documents, editor, sources, access); built as the second file `ui_manage.js`, see below |
| `manage-shims/` | chunk-side stand-ins for the runtime modules `manage/` imports; they read what `entry/expose.ts` publishes |
| `layout/` | `place.ts` (pure), `Grid.tsx`, `Stage.tsx` |
| `pages/` | `Overview`, `DashboardPage` |
| `ui/` | `Sheet`, `MoreInfo`, overlays, `useDialog` |
| `cards/` | built-in cards (`clock`, `sensor`, `light`, `entities`), `Placeholder` |
| `features/` | dashboard features (night, safety, …): `index.ts` registry, `FeatureLayer` |
| `dash.css`, `styles.ts` | base styles; `styles.ts` lists every stylesheet (a card group adds its own file there) |

## Card contract (`contract.ts`)

```ts
interface CardDefinition {
  component?: ComponentType<CardProps>   // exactly one of component / element
  element?: string                       // custom element: setConfig(config), property `states`
  schema: JSONSchema                     // same as the card's entry in app/cards.json; filled at runtime from GET /cards
  attributes?: string[]                  // extra entity attributes to forward
  size?: (config) => { columns: number; rows: number }   // 12-column grid, row = 56 px, default 3x2
  chrome?: boolean                       // false: drawn bare (no surface, padding, title row)
  ownTitle?: boolean                     // true: the card draws config.name itself
  grow?: number                          // stage side column: flex weight, 0 = natural height (default 1)
}
interface CardProps { config: CardConfig; dashboard: DashboardApi; readonly: boolean }
interface DashboardApi {
  id; title; view: {id,title}; views; setView(id); layout: {type,width?,height?};
  canControl; featureControl; features; cards(type?): CardConfig[]
}
```

Entities in `config` are already qualified (`connector/entity`); `readonly`
and `confirm` are resolved per card by the server.

### Registering a card

Add one line to `cards/index.ts` (`builtinCards`): `'weather': weather`. Types
not registered show the "not available yet" placeholder. `window.__lyndrix_dashboard.registerCard(type, definition)` exists, but it is
not how a card package brings its cards and it never takes a name that is in
use: a registered type, a built-in type or a type the server assigns to a
package is refused with one warning, whenever the call comes. Card packages: `GET /cards` names each type's owner and each
package's state (`packCatalog.ts`); `packLoader.ts` loads the bundle
(`/api/plugins/<id>/static/ui_bundle.js?v=<version>`) of an `active` or `leaving`
package when the open dashboard's `card_types` use one of its types, once per page
life (a failed load waits for the next dashboard open or reload event). `registry.ts`
registers only the types the server lists for that package, with the server's schema
and attributes; `packs.ts` holds the pure rules (tests: `tests-ui/packs.test.ts`).
Until the bundle is in, the card's cell shows a placeholder (loading, failed, or the
package lacks the type). The management UI lists the packages under the sources tab.

A card whose connector has no usable access is not rendered; the host shows a
notice in its place. A card that throws is caught by an error boundary.

## Features

A feature of the document (`night`, `safety`, `away`, `guests`) that needs its
own UI registers a component in `features/index.ts`; it gets
`FeatureProps { config, dashboard }` and is rendered once per page in the
overlay layer (scaled with the stage). Cards read feature data from
`dashboard.features`.

## Host API (`hostApi.ts`, also `window.__lyndrix_dashboard`)

```ts
useEntity(id): EntityState | undefined
useEntities(ids, compute?)                 // memoised by value
useBusy(id): boolean                       // an action is in flight (the request, then up to 4 s for the stream)
useLinkOpen(): boolean                     // is the live stream open? marks shown state as possibly stale;
                                           // controls do not wait for it
useLink(); useConnectors()
useTimers(); useNotices()                  // pushed by the view's stream (events `timers`, `notices`)
createTimer(label, seconds, room?); deleteTimer(id); dismissNotice(id); serverNow(): number
useCardData(cardId, refreshMs = 60000): { data, fetchedAt, loading, available, error, reload }
call(entity, action, data?): Promise<boolean>     // always sent, also without an open stream; one request per entity:
                                                  // a later call waits, the latest wins (replaced ones resolve false);
                                                  // STOP_LIKE actions go out at once; handles confirmation,
                                                  // toasts every error
canDo(entity, action): boolean                    // offer this control? (schema, read-only, allowed actions)
query(kind, params)                               // `image` returns a Blob
openMore(entityId, title?)                        // generic more-info popup
openSheet(node | () => node); closeSheet()
navigate(path)                                    // a path starting with `?` stays on the plugin page
toast(text, tone?); Icon; t(key, params?)
```

Cards without a data route: `useCardData` reports `available: false` on 404/405.

## Sheet

```tsx
<Sheet title icon size="wide" | "mid" head? onClose?>…</Sheet>   // + <Section>
openSheet(<Sheet title="…" icon="…">…</Sheet>)
```

One sheet at a time, closed on view change and unmount, and when the dashboard document is reloaded (the page
replaces the session; `uiState.ts` closes sheets and cancels an open confirm question then). Scrim, title row with
icon, close button, Escape (topmost layer only), focus moves in and returns,
`role="dialog" aria-modal`, the page behind is `inert`, the body scrolls. It
renders inside the layout's own coordinate space (scaled with the stage in the
stage skin). `openMore` uses the same frame.

## CSS conventions

Everything is prefixed `ed-` and lives under `.ed-root`. Skin classes
`ed-root--grid` (uses the shell's `lx-card`, so glass rules apply) and
`ed-root--stage` (flat glass). Sizes are `em` of the root font size (14 px grid,
16 px stage). Helpers: `ed-live` (dims while the stream retries), `ed-busy`,
`ed-clip`, `ed-num`, `ed-tap`, `ed-tone--*`. Grid widths are container queries
on `.ed-page--grid`.

## Management UI as a second file

`?manage=1` (documents, YAML editor, sources, access) lives in `manage/` and is built separately as
`app/ui/static/ui_manage.js` (`vite.manage.config.ts`, same externals, globals and target as the main build;
`npm run build` runs both and neither empties the output folder). The wall tablets never open it, so they never
download or parse it. Measured: `ui_bundle.js` 374 KiB raw / 101 KiB gzip, `ui_manage.js` 119 KiB raw / 30 KiB gzip
(`npm run size` checks both budgets).

- **Loading.** `index.tsx` renders `entry/loader.tsx` for a `?manage=1` address. It shows a loading state, adds a
  `<script>` for the chunk (once per page; a failed tag is removed, "Erneut versuchen" adds a new one) and renders
  the chunk's root component, which the chunk registers on `window.__lyndrix_edash_manage`. "Verwalten" and
  "Bearbeiten" start the load on hover, focus and click so it is usually done when the page opens.
- **Where the chunk finds its URL.** The shell loads `.../static/ui_bundle.js?v=<version>`. The loader captures
  `document.currentScript.src` while the main bundle is evaluated (afterwards it is null) and swaps the file name for
  `ui_manage.js`, keeping folder and `?v=`. If there is no script address (the bundle was not started from a script
  tag) it falls back to `/api/plugins/<plugin id>/static/ui_manage.js` without a version. The preview harness loads
  `/ui_bundle.js?v=preview` the same way, so the chunk comes from `/ui_manage.js?v=preview`.
- **No second copies.** Singletons (API client and `DashApiError`, the location store with the unsaved-changes guard,
  the toast/sheet/confirm stores) must be one instance, so the main bundle publishes them on one global
  (`window.__lyndrix_edash_shared`, `entry/expose.ts`) and `vite.manage.config.ts` aliases the runtime imports of
  `manage/` (`../api`, `../location`, `../uiState`, `../ui/Sheet`, `../icons` …) to the shims in `manage-shims/`.
  A module that `manage/` imports from the runtime and is not in that list is bundled into the chunk a second time:
  add it to `expose.ts`, a shim and the alias list. Copies that are accepted: the lucide icon factory (about 1 KB) and
  the manage-only icons.
- **Styles.** `manage/manage.css` is injected by the chunk (`manage/manageStyle.ts`); the few rules the main
  bundle's own pages need from it are in `entry/entry.css`.

## Dev preview

`npm run build && npm run preview:build`, then `python dev/serve.py` (it serves `/ui_manage.js` too; `POST /dev/chunk-fail` makes the next load fail). See the
header of `dev/serve.py` for the addresses (`?dashboard=demo-haus`,
`?dashboard=wall`, `&as=viewer`, `&theme=light`; `?dashboard=demo-pack` with
`POST /dev/pack/variant?name=ok|lacks|override|throw|slow|element` for card packages).

## Tests

`npm test` bundles `tests-ui/*.test.ts` with esbuild and runs `node --test`.
