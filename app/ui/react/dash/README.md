# Dashboard runtime (frontend)

Entry: `index.tsx` (`Root`, exported as the plugin's `PluginApp`). Addresses:
`?legacy=1` old wall, `?dashboard=<id>[&view=<id>]` a dashboard, otherwise the
list (`GET /dashboards`; exactly one entry opens it unless `?overview=1`),
`?kiosk=1` no chrome. Navigation uses `pushState` and `location.ts`; nothing
global is patched.

## Layout of the folder

| path | role |
|---|---|
| `types.ts`, `api.ts`, `errors.ts` | wire types, fetch client (`DashApiError`), error code to text key |
| `sse.ts`, `stream.ts`, `feeds.ts` | pure SSE parser, view stream with backoff/watchdog, timers/notices polling |
| `kv.ts`, `store.ts`, `session.ts`, `uiState.ts` | stores (entities by qualified id, link, busy, toasts, confirm, sheet) |
| `actions.ts`, `cardData.ts` | `call()` and card data |
| `contract.ts`, `registry.ts`, `CardHost.tsx`, `ElementCard.tsx` | card contract, registry, host frame, custom-element adapter |
| `hostApi.ts` | the host API (module exports and `window.__lyndrix_dashboard`) |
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
not registered show the "not available yet" placeholder. A custom element can
be registered at runtime with
`window.__lyndrix_dashboard.registerCard(type, definition)` (overrides a
built-in). `loadCardBundle(pluginId)` in `registry.ts` is the unused seam for
third-party bundles.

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
useBusy(id): boolean                       // an action is in flight (max 4 s)
useLinkOpen(): boolean                     // controls stay disabled until true
useLink(); useConnectors()
useTimers(); useNotices()                  // pushed by the view's stream (events `timers`, `notices`)
createTimer(label, seconds, room?); deleteTimer(id); dismissNotice(id); serverNow(): number
useCardData(cardId, refreshMs = 60000): { data, fetchedAt, loading, available, error, reload }
call(entity, action, data?): Promise<boolean>     // refuses locally while the link is down,
                                                  // handles confirmation, toasts every error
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

One sheet at a time, closed on view change and unmount. Scrim, title row with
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

## Dev preview

`npm run build && npm run preview:build`, then `python dev/serve.py`. See the
header of `dev/serve.py` for the addresses (`?dashboard=demo-haus`,
`?dashboard=wall`, `&as=viewer`, `&theme=light`, `&demo=element|error`).

## Tests

`npm test` bundles `tests-ui/*.test.ts` with esbuild and runs `node --test`.
