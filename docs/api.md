# API der Dashboards

Die Routen der Dashboards (Dashboard-Host) und was alle Dashboards teilen (Timer, Hinweise, Jarvis). Sie liegen
unter `/api/plugins/lyndrix.plugin.extended_dashboards/`. Die Routen für Quellen und Dokumente (`/sources…`,
`/documents…`) beschreibt [Quellen](quellen.md).

Die Routen der früheren Wandansicht (`/config`, `/state`, `/stream`, `/action`, `/tasks`, `/calendar`, `/away`,
`/image/…`, `/admin/…`, `/tablets`) gibt es seit 0.6.0 nicht mehr; ihr Ersatz steht im README unter
„Umstieg auf 0.6.0“.

Kurz:

- **Jede Route** verlangt zuerst das Leserecht `plugin:lyndrix.plugin.extended_dashboards:api:read` (der Core
  prüft es, ohne Anmeldung gibt es 401, ohne das Recht 403). Danach entscheiden die Rechte je Dashboard
  ([Rechte je Dashboard](rechte.md)) über den Aufrufer.
- **Unbekannt und unsichtbar sehen gleich aus:** ein Dashboard, eine Ansicht oder eine Entity, die es nicht gibt,
  und eine, die der Aufrufer nicht sehen darf, liefern dieselbe Antwort (404, gleicher Text).
- **Fehler** haben immer die Form `{"error": {"code": "…", "message": "…"}}`, manchmal mit `detail` oder `issues`.
  `message` ist ein fester, für den Aufrufer verfasster Text, nie der Text einer Ausnahme oder ein Trace. Rohtexte
  des Git-Bausteins (können Konten und Hosts nennen) stehen nur für Superadmins in `detail`: bei
  `POST /sources/{name}/sync` (`sync_failed`, `message` ist dann immer „the remote reported an error (details are
  shown to administrators)“), beim Speichern/Löschen (`write_failed`, `read_only`) und bei `check-write`.
  Der `code` ist stabil, `message` ist nur für Menschen.
- Entities heißen immer `<konnektor>/<entity_id>`, z. B. `demo/light.kitchen`.

## Übersicht

| Methode und Pfad | Recht | Zweck |
|---|---|---|
| `GET /dashboards` | read | alle für den Aufrufer sichtbaren Dashboards |
| `GET /dashboards/{id}` | read | ein Dashboard, gefiltert auf den Aufrufer (ETag, 304) |
| `POST /dashboards/{id}/stream/ticket?view=` | read | Ticket für den Live-Stream einer Ansicht |
| `GET /dashboards/{id}/stream?ticket=` | Ticket | Live-Zustände einer Ansicht (Server-Sent Events) |
| `POST /dashboards/{id}/action` | read + Schaltrecht des Dashboards | eine Entity schalten |
| `POST /dashboards/{id}/query` | read (+ Bearbeiten für `registries`) | Verlauf, Kalender, Aufgaben, Bild, Register |
| `POST /dashboards/{id}/away` | read + Schaltrecht für Features | die konfigurierten „Weg“-Schritte ausführen; prüft vorher offene Fenster (siehe „Weg-Modus“) |
| `GET /dashboards/{id}/cards/{card_id}/data?view=` | read + Sichtrecht der Ansicht | Daten, die der Host für eine Karte `checks` oder `pipeline` selbst holt |
| `GET /connectors` | read | Konnektoren und der eigene Zugang (nie Zugangs-IDs) |
| `GET /cards` | read | Kartentypen und Features mit Schema |
| `GET /access`, `PUT /access` | `config:manage` | `access.yaml` der Quelle `local` lesen und speichern |
| `GET /status` | read | Zustand des Plugins, des Katalogs und des Hosts (siehe unten) |
| `GET /timers`, `POST /timers`, `DELETE /timers/{id}` | read / write | Timer (siehe „Timer, Hinweise, Jarvis“) |
| `GET /notices`, `DELETE /notices/{id}` | read / write | Hinweise lesen, ausblenden |
| `POST /notify`, `DELETE /notify/{key}` | `notify_token` | Hinweis-Webhook |
| `POST /jarvis/session?client=` | write | Jarvis-Adresse und Token eines Tablets |

## Dashboards

### `GET /dashboards`

```json
{"dashboards": [{"id": "house", "title": "Haus", "icon": "home", "nav": true,
                 "views": [{"id": "main", "title": "Main"}], "default_view": "main",
                 "can_control": true, "feature_control": true,
                 "url": "/apps/lyndrix-plugin-extended_dashboards/dashboards?dashboard=house"}]}
```

Nur Dashboards, die der Aufrufer sehen darf, und darin nur seine Ansichten.

### `GET /dashboards/{id}`

```json
{
  "dashboard": {"id": "house", "views": [ … ], "features": { … }},
  "etag": "3f1c…",
  "url": "/apps/lyndrix-plugin-extended_dashboards/dashboards?dashboard=house",
  "views": ["main"],
  "default_view": "main",
  "can_control": {"main": true},
  "feature_control": true,
  "manage": false,
  "card_types": ["light", "sensor"],
  "connectors": [{"connector": "demo", "access": "ok", "phase": "connected", "account_kind": "shared"}]
}
```

- `dashboard` ist das Dokument **so, wie der Aufrufer es sehen darf**: Ansichten ohne Recht fehlen ganz, Felder nur
  für den Host (`x-server-only`) und Rechte-Angaben sind entfernt.
- `card_types` nennt die Kartentypen im Dokument, damit die Oberfläche nur diese lädt.
- `connectors` zeigt je Konnektor, ob der Aufrufer einen Zugang hat (`access`: `ok`, `missing`,
  `personal_required`, `unavailable`) und in welchem Zustand er ist (`phase`). Zugangs-IDs stehen nie darin.
- **ETag:** Der Header `ETag` ist `"<etag>-<prüfsumme der Konnektorzustände>"`. Mit `If-None-Match` und demselben
  Wert antwortet der Host mit `304`. Der Wert ist je Aufrufer verschieden (er hängt an dessen Rechten); das Feld
  `etag` im Körper ist der ETag der Rechte allein und wird für den Stream gebraucht.

## Live-Stream

Ein `EventSource` kann keinen `Authorization`-Header senden. Deshalb in zwei Schritten:

1. `POST /dashboards/{id}/stream/ticket?view=main` (ohne `view`: die Startansicht) →
   `{"ticket": "…", "expires_in": 60, "view": "main"}`.
2. `GET /dashboards/{id}/stream?ticket=…` innerhalb von 60 Sekunden öffnen.

Das Ticket ist an **Benutzer, Dashboard, Ansicht und den Rechte-ETag** gebunden. Beim Verbinden rechnet der Host
die Rechte des Benutzers neu aus. Haben sie sich seit dem Ticket geändert, kommt `409 grant_changed` – das
Dashboard neu laden und ein neues Ticket holen. Ein Ticket der alten Wand-Route gilt hier nicht und umgekehrt.

Ein Ticket ist **nicht einmalig**: Bis es abläuft, öffnet es beliebig viele Streams – aber nur für genau diesen
Benutzer, dieses Dashboard, diese Ansicht und diesen Rechtestand. Es steht in der Adresse und damit womöglich im
Zugriffsprotokoll eines Proxys; deshalb lebt es nur eine Minute und gilt für nichts anderes als den Stream.

Kein Ticket bekommen:

- der System-Schlüssel (`403 stream_needs_user`) – ein Stream gehört immer einem Benutzer;
- ein Zugang, dessen Rechte von denen seines Benutzers abweichen, z. B. ein eingeschränkter API-Schlüssel
  (`403 stream_not_available`). Der Stream prüft später mit den Rechten des Benutzers; damit er nie mehr zeigt als
  der Zugang selbst sehen darf, gibt es dann gar keinen.

Die Rechte eines Benutzers liest der Stream über `core.api.user_permission_checker` (Core-API 1.15), also genau
so, wie der Core eine Anmeldung dieses Benutzers beurteilt – das Superadmin-Kennzeichen eingeschlossen. Ein
älterer Core bietet das nicht: Dort bekommt ein Konto, das seine Rechte nur über das Superadmin-Kennzeichen hat,
keinen Stream (`403 stream_not_available`).

### Ereignisse

| Ereignis | Inhalt |
|---|---|
| `snapshot` | `{dashboard, view, etag, states, connectors}` – alle Zustände der Ansicht; kommt zuerst und nach jeder Neusynchronisierung erneut |
| `state` | `{"<konnektor>/<entity>": zustand \| null, …}` – nur geänderte Entities, 150 ms gesammelt; `null` heißt „weg“ |
| `status` | `{"connectors": [ … ]}` – Zugang oder Verbindungszustand eines Konnektors hat sich geändert |
| `timers` | `{now, timers}` – genau der Körper von `GET /timers`. Nur auf Streams, deren **Ansicht** eine Karte `timer` hat (in jedem Bereich): einmal direkt nach dem `snapshot` (auch nach jeder Neusynchronisierung), danach bei jeder Änderung (starten, löschen, auch durch eine andere Instanz) |
| `notices` | `{notices}` – genau der Körper von `GET /notices`; wie `timers`, für Ansichten mit einer Karte `notices` |
| `ping` | `{"now": <unix-zeit>}` alle 15 Sekunden ohne andere Nachricht |
| `reload` | `{"reason": "access_changed" \| "dashboard_changed" \| "stopping"}` – der Stream endet; Dashboard neu laden |
| `error` | `{code, message}` – der Stream konnte nicht starten (z. B. Grenze erreicht oder Host gestoppt); er endet |

`reload` mit `stopping` kommt, wenn das Plugin angehalten oder neu geladen wird. Wird der **Core selbst** beendet
oder neu gestartet, bricht die Verbindung nach wenigen Sekunden ohne `reload` ab. Der Browser muss also auch ein
Ende ohne `reload` wie einen Verbindungsabbruch behandeln: warten, Dashboard neu laden, neues Ticket holen.

`timers` und `notices` gehören dem ganzen Plugin, nicht einem Dashboard: Jeder Benutzer mit dem Leserecht auf das
Plugin sieht sie (wie über `GET /timers` und `GET /notices`), es wird nichts je Dashboard gefiltert. Sie fließen nur über offene
Streams; nach dem Beenden eines Streams wird nichts mehr an ihn gesendet. Eine Ansicht ohne diese Karten bekommt
keines der beiden Ereignisse.

Ein Zustand hat die Felder `s` (Zustand), `a` (Attribute), `lc`, `lu` (letzte Änderung, letzte Aktualisierung) und
`registry_id`. Andere Felder gibt der Host nicht weiter.

**Nur die Ansicht:** Ein Stream trägt nur die Entities der angefragten Ansicht und der Features (Weg, Gäste, …),
nie die anderer Ansichten. Jede Ansicht hat ihren eigenen Stream.

**Attribute:** Weitergegeben werden nur `friendly_name`, `device_class`, `unit_of_measurement`,
`supported_features`, `icon`, `entity_picture` und die Attribute, die die Karte der Entity braucht (Schema der
Karte, `attributes` in der Konfiguration). Tokens und Zugangsdaten (`access_token`, …) werden immer entfernt, ein
`entity_picture` mit Token in der Adresse ebenso. Dieselbe Funktion filtert Stream, Snapshot und Verlauf.

**Neu prüfen:** Der Host prüft jeden offenen Stream mindestens jede Minute gegen die aktuellen Rechte und
Gruppen des Benutzers und sofort, wenn sich ein Dashboard oder `access.yaml` ändert. Passt etwas nicht mehr,
bekommt der Browser `reload` und der Stream endet; die Verbindung zum Konnektor wird sofort freigegeben.

**Grenzen:** höchstens `max_streams_per_user` Streams je Benutzer (`429 too_many_streams`) und
`max_streams_total` insgesamt (`503 stream_capacity`).

## Schalten

`POST /dashboards/{id}/action`

```json
{"entity": "demo/light.kitchen", "action": "turn_on", "data": {"brightness_pct": 40}, "confirmed": false}
```

Antwort: `{"ok": true}`. Der neue Zustand kommt über den Stream; die Antwort des Konnektors wird nicht
weitergegeben.

Geprüft wird zweimal: zuerst die Rechte des Dashboards (Schaltrecht, `control` der Entity, `readonly`, erlaubte
Aktionen), dann im Konnektor-Host (Zugang, erklärte Aktion, Parameter, Bestätigung). Fehlercodes:

| Status | Code | Bedeutung |
|---|---|---|
| 400 | `invalid_body` | Körper kein JSON-Objekt, unbekanntes Feld, falscher Typ |
| 413 | `too_large` | Körper größer als 16 KiB |
| 404 | `dashboard_not_found`, `entity_not_found` | gibt es nicht oder nicht sichtbar |
| 403 | `control_forbidden` | kein Schaltrecht für dieses Dashboard / diese Ansicht |
| 403 | `not_controllable`, `readonly`, `action_not_allowed` | die Konfiguration erlaubt es nicht |
| 403 | `action_not_declared`, `no_access` | der Konnektor kennt die Aktion nicht; kein Zugang |
| 409 | `confirmation_required` | die Entity verlangt Bestätigung – erneut mit `"confirmed": true`; bei `/away`: Fenster offen oder unbekannt (`error.openings`) |
| 422 | `bad_parameter` | Parameter passen nicht zum Schema der Aktion |
| 429 | `rate_limited` | mehr als `actions_per_minute` Aufrufe je Benutzer |
| 503 | `not_connected` | der Konnektor konnte den Zugang nicht verbinden (Verbindungsgrenze erreicht, Dienst nicht erreichbar, Zugangsdaten abgelehnt – dann `detail: auth_failed`); später erneut versuchen |
| 503 | `connector_unavailable`, `not_ready` | Konnektor nicht da; Host startet noch |
| 502 | `rejected` | der Konnektor hat abgelehnt; sein Code steht in `detail` |
| 502/504 | `bad_reply`, `timeout` | der Konnektor hat unbrauchbar oder nicht rechtzeitig geantwortet |

Schalten braucht **keinen** offenen Stream, auch nicht auf derselben Core-Instanz: Hinter einem Lastverteiler
landen Stream und Aktion oft auf verschiedenen Instanzen. Ist der Zugang dort nicht verbunden, verbindet der
Konnektor ihn für den Aufruf; die Antwort kann dann bis zu 25 s dauern (bei verbundenem Zugang höchstens 10 s).
Der neue Zustand erscheint in jedem Stream, der die Entity zeigt – auf jeder Instanz, deren Konnektor den
Zustand vom Dienst bekommt.

Die Begrenzung zählt **jeden** Aufruf, auch einen abgelehnten: Sie greift vor der Prüfung, ob der Aufrufer das
Dashboard sehen und die Entity schalten darf. Wer viele unerlaubte Aufrufe schickt, verbraucht also sein eigenes
Kontingent und bekommt danach `429` statt `403`/`404`. Gezählt wird je Benutzer und je Core-Instanz.

## Abfragen

`POST /dashboards/{id}/query`

```json
{"kind": "history", "params": {"entity_id": "demo/sensor.power", "from": 0, "to": 3600}}
```

- `kind` ist einer von `history`, `calendar`, `todo`, `image`, `registries`; alles andere ist `422 bad_query` –
  auch `states`, das nur der Host selbst sendet (Weg-Modus).
- `params.entity_id` darf voll (`demo/sensor.power`) oder kurz (`sensor.power`) sein; kurz gilt `connector` aus
  dem Körper, sonst der Standard-Konnektor des Dashboards. Die Entity muss für den Aufrufer sichtbar sein.
- `registries` (Bereiche, Geräte, Entities des Konnektors, für den Editor) nur mit Bearbeitungsrecht für das
  Dashboard (`config:manage`), sonst `403 manage_required`.
- `image` antwortet mit den Bildbytes (`Content-Type` des Bildes, `X-Content-Type-Options: nosniff`, eine
  `Content-Security-Policy` mit `sandbox`), alle anderen mit `{"kind", "result"}`.
- Der Verlauf geht durch denselben Attributfilter wie der Stream.
- Körper höchstens 8 KiB; eigenes Limit je Benutzer (`429 rate_limited`).
- Wie beim Schalten ist kein offener Stream nötig; Fehlercodes `not_connected`, `connector_unavailable`,
  `rejected`, `bad_reply`, `timeout` wie dort.

## Weg-Modus

`POST /dashboards/{id}/away` mit leerem Körper, `{}` oder `{"confirmed": true|false}` – jedes andere Feld oder ein
anderer Typ ist `400 invalid_body`. Der Host führt die Schritte aus `features.away.steps` in ihrer Reihenfolge aus –
Entities und Aktionen kommen **nur** aus der Konfiguration, der Browser bestimmt nichts. Ein fehlschlagender
Schritt hält die anderen nicht auf.

Reihenfolge der Prüfungen: Ratenbegrenzung, Dashboard sichtbar, Schaltrecht für Features
(`403 feature_control_forbidden`), Folge eingerichtet (sonst `404 feature_not_configured`). Danach die
**Fensterprüfung**: Ist `features.away.check_openings` nicht `false` und nennt `features.safety.openings`
Entities, fragt der Host deren Zustand beim Konnektor ab – eine Abfrage `states` je Konnektor und Zugang, alle
gleichzeitig, mit den üblichen Wartezeiten (10 s verbunden, sonst 25 s). Kein offener Stream nötig.

| Zustand beim Konnektor | Ergebnis |
|---|---|
| `on` | `open` |
| `off` | `closed` (erscheint nicht in der Liste) |
| alles andere: `unavailable`, `unknown`, Entity fehlt in der Antwort, Konnektor ohne Fähigkeit `state` oder nicht da, kein Zugang für dich, Abfrage abgelehnt oder Zeit abgelaufen | `unknown` |

Gibt es offene oder unbekannte und der Körper trägt nicht `"confirmed": true`, antwortet der Host mit
`409 confirmation_required` und führt **nichts** aus:

```json
{"error": {"code": "confirmation_required",
           "message": "windows or doors are open or their state is unknown - confirm to leave anyway",
           "openings": [{"entity": "demo/binary_sensor.window_example", "name": "Fenster Test", "state": "open"},
                        {"entity": "demo/binary_sensor.door_example", "state": "unknown"}]}}
```

`openings` steht in der Reihenfolge der Konfiguration, `name` nur, wenn eingetragen. Zeig die Liste an und schick
denselben Aufruf mit `{"confirmed": true}`, wenn der Benutzer trotzdem gehen will. Mit `confirmed: true`, wenn
alles geschlossen ist, oder ohne Prüfung (`check_openings: false`, keine `safety.openings`) laufen die Schritte;
die Antwort nennt dieselbe Liste in `openings` (`[]`, wenn nichts offen oder unbekannt war):

```json
{"ok": true,
 "steps": [{"entity": "demo/switch.coffee", "action": "turn_off", "name": "Kaffee", "ok": true}],
 "openings": [{"entity": "demo/binary_sensor.window_example", "name": "Fenster Test", "state": "open"}]}
```

`confirmed` bestätigt nur die Fenster; die Schritte selbst laufen immer bestätigt (der Druck auf den Knopf ist
ihre Bestätigung). Den Zustand der Fenster zu lesen erlaubt das Recht, das Dashboard zu sehen (Feature-Entities);
die Folge auszuführen weiter nur das Schaltrecht für Features. Eine gescheiterte Prüfung hält niemanden auf – sie
erzwingt nur die Bestätigung. Der Browser darf weiter vorab aus dem Stream warnen; maßgeblich ist die Antwort
des Hosts. Ein Schritt, dessen Zugang nicht verbunden werden kann, steht mit `error.code: not_connected` in
`steps`.

## Kartendaten: `GET /dashboards/{id}/cards/{card_id}/data`

Für Karten, deren Daten der Host selbst holt (heute `checks` und `pipeline`). Der Browser kennt die Adressen und
Projekt-IDs der Karte nicht (`x-server-only`); der Host liest sie aus dem geprüften Dokument und gibt nur Namen
und Ergebnisse zurück.

Anfrage: `GET /dashboards/house/cards/health/data?view=admin` – `view` ist die Ansicht, in der die Karte steht
(ohne: die Startansicht des Aufrufers). Es gelten dieselben Regeln wie bei `GET /dashboards/{id}`: Leserecht,
Dashboard sichtbar, Ansicht sichtbar; die Karte muss in **dieser** Ansicht stehen.

```json
{
  "type": "checks",
  "data": {
    "now": 1790000000,
    "nodes": [{"name": "Node A", "ok": true, "ms": 12, "detail": null}],
    "apps": [{"name": "App B", "ok": false, "ms": 31, "detail": "HTTP 502"}]
  },
  "fetched_at": 1790000000
}
```

`data` hat bei `checks` die Form `{now, nodes, apps}`, bei `pipeline` die Form `{configured, tasks, errors?}` mit
`title`, `status`, `project`, `updated` je Aufgabe. Die Adresse und das Token von Vikunja für `pipeline` kommen aus
den Einstellungen `vikunja_url` und `vikunja_token`; fehlen sie, ist `configured` `false`. Die Antwort hat
`Cache-Control: no-store`.

**404-Regel:** Unbekanntes oder unsichtbares Dashboard, unsichtbare oder unbekannte Ansicht, unbekannte Karte und
eine Karte ohne Host-Daten (z. B. `room`) antworten alle mit demselben Körper
`{"error": {"code": "card_not_found", "message": "card not found"}}` – nichts verrät, welcher Fall vorlag.
Die Anfragen sind je Benutzer begrenzt (`429 rate_limited`, eigener Zähler neben Schalten und Abfragen).

**Abfragen:** Alle 30 Sekunden genügen – der Host merkt sich das Ergebnis je Dashboard-Revision, Ansicht und
Karte (`checks` 20 s, `pipeline` 60 s). Auch 50 Browser lösen so nur eine Prüfrunde aus. Eine geänderte
Dokumentversion holt sofort neu. `fetched_at` ist der Zeitpunkt der Prüfung, nicht der Anfrage.

## Konnektoren, Karten, Rechte

- `GET /connectors` – je Konnektor Name, Version, Zustand, Fähigkeiten und der **eigene** aufgelöste Zugang als
  `{"label", "scope"}` mit Zugangsstatus. Keine Zugangs-IDs, keine Zugänge anderer Benutzer. Dazu `accounts_api`
  (ab 0.5.0): wo die Zugänge dieses Konnektors verwaltet werden,

  ```json
  "accounts_api": {"plugin": "lyndrix.connector.ha", "base": "/api/plugins/lyndrix.connector.ha",
                   "permission": "plugin:lyndrix.connector.ha:accounts.manage", "manage": true}
  ```

  oder `null`. `base` ist die Routen-Basis des Konnektor-Plugins im selben Core (darunter `GET /accounts`,
  `PUT`/`DELETE /accounts/{id}`, `POST /accounts/test`, siehe `connector-contract.md`), `permission` das Recht, das
  der Konnektor für Änderungen verlangt, `manage`, ob der Aufrufer es hat. `null` steht bei Konnektoren ohne
  `account_schema` und immer dann, wenn kein aktives Plugin `lyndrix.connector.<name>` der Art `connector` geladen
  ist (z. B. beim eingebauten Demo-Konnektor). Der Host reicht keine Zugangsdaten durch: Der Browser spricht für die
  Zugänge direkt mit dem Konnektor-Plugin, und dieses prüft das Recht selbst.
- `GET /cards` – `{"cards": [{type, title, description, schema, attributes, plugin, control}], "features": [ … ],
  "packs": [{plugin, version, types, state, problems}]}`. `plugin` ist `null` bei eingebauten Karten, sonst die ID des
  Karten-Pakets (`lyndrix.card.<name>`), dessen Bundle der Browser lädt; `control` sagt, ob das Schema irgendwo das
  Schalten erlaubt (`x-entity` mit `control`). `packs` führt die angemeldeten Pakete (`state` `active` oder
  `leaving`, `types` sortiert), Pakete, die der Host kennt, die aber gerade nicht geladen sind (`state` `missing`,
  `version` `null`, `types` die erinnerten Typnamen: „Paket X ist nicht geladen“), und Pakete, deren Anmeldung
  abgelehnt wurde (`state` `refused`, `version` `null`, `plugin` `null` bei Nachrichten ohne gültige Plugin-ID);
  `problems` sind `{code, message, types?}`, höchstens 5 je
  Paket. Siehe `card-contract.md`.
- `GET /access` (`config:manage`) – `{source, path, content, revision, content_hash, error, registration}`;
  `PUT /access` mit `{"text", "expected_revision"?, "expected_hash"?}` speichert wie `PUT /documents` (Prüfung,
  neue Revision, `409` bei veralteter Revision, `422 invalid_document` bei Fehlern). Danach meldet der Host Rechte
  und Rollen neu an.

## Timer, Hinweise, Jarvis

Sie gehören dem ganzen Plugin, nicht einem Dashboard.

- `GET /timers` → `{now, timers}`. `POST /timers` mit `{"label", "seconds", "client_id"?, "room"?}` → `201
  {"timer": …}`; `room` muss die `id` einer Karte `room` eines Dashboards sein (`422` sonst), `client_id` ein
  Tablet, das in der Tablet-Liste der früheren Wandansicht steht (`404` sonst – die Oberfläche startet den Timer
  dann ohne Tablet). `DELETE /timers/{id}` beendet ihn.
- `GET /notices` → `{notices}`; `DELETE /notices/{id}` blendet einen Hinweis für alle aus. `POST /notify` und
  `DELETE /notify/{key}` sind der Webhook für Automationen (`Authorization: Bearer <notify_token>`, ohne Anmeldung;
  `503`, solange kein `notify_token` gesetzt ist). Felder: README, „Hinweise per Webhook“.
- `POST /jarvis/session?client=<kennung>` → Adresse und Token der Jarvis-Gegenstelle dieses Tablets
  (`Cache-Control: no-store`). Verlangt `api:write`.

Änderungen an Timern und Hinweisen erreichen offene Streams als Ereignisse `timers` und `notices` (siehe oben).

## `GET /status`

```json
{
  "ready": true,
  "migration": {"at": "2026-12-01T10:00:00Z", "config": 1, "tablets": 0, "timers": 0, "notices": 0, "found": []},
  "settings": {"vikunja_set": false, "notify_token_set": true},
  "jarvis": {"enabled": false, "error": null, "tablets_with_url": null, "tablets_with_token": 0},
  "catalog_version": 12,
  "problems": [],
  "wall_derivation": {"error": null},
  "dashboards_host": {
    "running": true, "streams": 2, "demo_connector": false,
    "connectors": [{"connector": "ha", "name": "Home Assistant", "version": "1.0.0", "state": "available"}],
    "registration": {"supported": true, "status": "registered", "permissions": 4, "roles": 1, "problems": 0},
    "card_packs": {"active": 1, "leaving": 0, "missing": 0, "refused": 0, "types": 2},
    "nav_entries": 1
  }
}
```

`migration` ist die Markierung der einmaligen Übernahme vom Wall Dashboard (`null`, wenn es nichts zu übernehmen
gab), `problems` die Dokumente mit Fehlern (ohne Einzelheiten; die stehen in `GET /documents`),
`wall_derivation.error` der Grund, falls die einmalige Umwandlung eines alten Wand-Dokuments scheiterte. Die Felder
der früheren Wandansicht (`configured`, `config_etag`, `config_errors`, `ha`, `streams`, `entities_*`) gibt es seit
0.6.0 nicht mehr.

`card_packs` zählt die Karten-Pakete dieser Instanz (`missing`: erinnert, aber nicht geladen; `refused`: Plugins, deren
Anmeldung abgelehnt wurde und die weder angemeldet noch erinnert sind) und die Kartentypen der angemeldeten.

Mit `config:manage` enthält `registration` zusätzlich `problem_list` (und `error`, falls die Anmeldung beim Core
scheiterte). Auf einem Core ohne Anmeldung von Rechten ist `supported` `false`, `status` `unsupported`, und
`nav_entries` ist `null`, wenn der Core keine Navigationseinträge kennt.

## Einstellungen

| Schlüssel | Standard | Bedeutung |
|---|---|---|
| `demo_connector` | `false` | eingebauter Demo-Konnektor `demo` mit erfundenen Entities, zum Ausprobieren ohne Home Assistant |
| `vikunja_url`, `vikunja_token` | leer | Vikunja für die Karte `pipeline` (Token in Vault) |
| `notify_token` | leer | Schlüssel des Hinweis-Webhooks; leer = Webhook aus (Vault) |
| `jarvis_url`, `jarvis_tokens` | leer | Gegenstelle der Karte `jarvis` je Tablet (Tokens in Vault) |
| `max_streams_per_user` | `10` | offene Dashboard-Streams je Benutzer (1–100) |
| `max_streams_total` | `200` | offene Dashboard-Streams je Instanz (1–5000) |
| `actions_per_minute` | `60` | Schalt- und Abfrageaufrufe je Benutzer und Minute (1–6000, je getrennt gezählt) |

## Navigation

Das Plugin hat keinen festen Eintrag in der Seitenleiste. Die Einträge meldet der Host zur Laufzeit an, in der
Gruppe „Dashboards":

- **Je Dashboard mit `nav: true` ein Eintrag.** Der Core kann einen Eintrag aber nur nach dem Plugin-Recht filtern,
  nicht nach einem Recht je Eintrag. Deshalb meldet der Host **nur Dashboards ohne `access.view`** (und mit
  mindestens einer Ansicht ohne eigenes Recht) an. Ein Dashboard mit eigenem Leserecht ist über die Übersicht der
  Dashboards erreichbar, aber nicht in der Seitenleiste – sonst sähen Benutzer ohne Recht seinen Titel.
- **Hat kein Dashboard einen Eintrag, steht dort der Eintrag „Dashboards" (Kennung `plugin.overview`).** Er führt
  zur Übersicht. So bleibt die Seite erreichbar, bevor es das erste Dashboard gibt und wenn alle Dashboards ein
  eigenes Leserecht oder `nav: false` haben. Sobald ein Dashboard einen Eintrag hat, entfällt er: Wer nur ein
  Dashboard sieht, bekommt in der Übersicht gleich dieses Dashboard, und die Seitenleiste zeigte es sonst doppelt.

Die Seite selbst bleibt unter ihrer Adresse (`/apps/lyndrix-plugin-extended_dashboards/dashboards`) erreichbar,
mit und ohne Eintrag: für Adressen von Wand-Tablets, für die Startseite der Shell und für Links. Von einem
Dashboard führt „Zurück" zur Übersicht, von dort geht es mit dem Recht `dashboards.manage` in die Verwaltung.

Die Einträge sieht nur, wer zwei Rechte des Cores hat: das allgemeine `api:read` (ohne es liefert `GET /api/nav`
nichts) und das Plugin-Recht `plugin:lyndrix.plugin.extended_dashboards`, nach dem der Core die Einträge filtert.
Das Leserecht dieses Plugins (`plugin:lyndrix.plugin.extended_dashboards:api:read`) allein reicht für die
Seitenleiste nicht, wohl aber für die Übersicht und die Dashboards selbst.

## Schnelltest

```bash
BASE=https://lyndrix.example/api/plugins/lyndrix.plugin.extended_dashboards
AUTH="Authorization: Bearer $LYNDRIX_API_KEY"   # ein persönlicher Schlüssel, nicht der System-Schlüssel

curl -s -H "$AUTH" "$BASE/dashboards"
curl -si -H "$AUTH" "$BASE/dashboards/house" | grep -i etag
TICKET=$(curl -s -X POST -H "$AUTH" "$BASE/dashboards/house/stream/ticket" | jq -r .ticket)
curl -sN "$BASE/dashboards/house/stream?ticket=$TICKET"          # snapshot, state …, Strg+C
curl -s -X POST -H "$AUTH" -H 'Content-Type: application/json' \
     -d '{"entity":"demo/light.kitchen","action":"turn_on"}' "$BASE/dashboards/house/action"
```
