# Konnektoren schreiben – der Bus-Vertrag

Ein **Konnektor** ist ein eigenes Lyndrix-Plugin (`kind: connector`, ID `lyndrix.connector.<name>`), das
Zustände aus einem Dienst (Home Assistant, Vikunja, eine Online-Prüfung …) an Extended Dashboards liefert und
Aktionen dorthin ausführt. Host und Konnektor sprechen nur über den Eventbus des Cores, innerhalb einer
Instanz. Diese Seite beschreibt, was der Host erwartet und was er prüft. Die Gegenseite im Host steckt in
`app/logic/connectors/`; ein vollständiges Beispiel ist der eingebaute Demo-Konnektor
(`app/logic/connectors/demo.py`), der nur über den Bus mit dem Host spricht.

> Stand: Die Laufzeit ist an Stream, Aktionen und Abfragen des Hosts angeschlossen (`docs/api.md`). Die Zugänge
> eines Konnektors verwaltet seit Host 0.5.0 der Reiter „Zugänge" (siehe
> [Zugänge verwalten](#zugänge-verwalten-die-http-routen)). Das Format unten ist das, gegen das ihr heute testen könnt.

## Überblick

```
Host                                   Konnektor
 │── dash:discover {} ───────────────────▶│
 │◀────────────────────────── dash:hello ──│  Name, Domains, Fähigkeiten, Aktionen, account_schema
 │◀─────────────────────── dash:accounts ──│  Zugänge (nur Metadaten)
 │── dash:want {account, entities} ──────▶│  Bedarf: jetzt verbinden
 │◀──────────────────────── dash:status ───│  connecting → connected
 │◀───────────── dash:state (full: true) ──│  danach nur Änderungen, höchstens alle 100 ms
 │── dash:call / dash:query ─────────────▶│  auch ohne dash:want: ebenfalls Bedarf
 │◀─────────── dash:call_result / …_result │  request_id zurückgeben
 │── dash:want {entities: []} ───────────▶│  60 s nach leerer Menge und letztem Aufruf trennen
 │◀─────────────────────────── dash:bye ───│  beim Entladen
```

**Bedarf** hat ein Zugang, solange `dash:want` für ihn eine nicht leere Menge nennt **oder** ein Aufruf
(`dash:call`, `dash:query`) für ihn läuft. Hinter einem Lastverteiler ohne Sitzungsbindung landen der Stream
eines Browsers und seine Aktionen auf verschiedenen Core-Instanzen; jede Instanz hat ihren eigenen Host und ihren
eigenen Konnektor. Eine Aktion darf deshalb nie voraussetzen, dass auf derselben Instanz ein Stream offen ist.

Alle Themen trägt der Konnektor in sein Manifest ein: `permissions.subscribe` = `dash:discover`, `dash:want`,
`dash:call`, `dash:query`; `permissions.emit` = `dash:hello`, `dash:accounts`, `dash:bye`, `dash:status`,
`dash:state`, `dash:call_result`, `dash:query_result`. Nachrichten **nicht** mit `cluster=True` senden: Der Host
verwirft alles, was von einer anderen Instanz weitergereicht wurde (Feld `_origin`).

## Nachrichten

### `dash:hello`

Beim Start und als Antwort auf jedes `dash:discover`:

```json
{
  "connector": "beispiel",
  "name": "Beispiel",
  "version": "1.2.0",
  "i18n_namespace": "beispiel",
  "domains": ["light", "sensor"],
  "capabilities": ["state", "actions", "history"],
  "actions": {
    "light": {
      "turn_on": {
        "brightness_pct": {"type": "int", "min": 1, "max": 100},
        "rgb_color": {"type": "rgb"}
      },
      "turn_off": {},
      "toggle": {}
    }
  },
  "account_schema": {
    "fields": [
      {"key": "url", "label": "Adresse", "type": "url", "required": true},
      {"key": "token", "label": "Token", "type": "secret", "required": true}
    ],
    "personal": true,
    "test": true
  }
}
```

- `connector`: `^[a-z][a-z0-9_-]{0,31}$`, für immer stabil.
- `domains`: die Home-Assistant-Domains, die der Konnektor liefert. Jede Domain in `actions` muss hier stehen.
- `capabilities`: Teilmenge von `state`, `actions`, `history`, `calendar`, `todo`, `image`, `registries`.
  Unbekannte Werte werden ignoriert (nie gewährt), der Rest der Nachricht gilt.
- `account_schema` fehlt → der Konnektor braucht keine Zugangsdaten und hat genau den Zugang `default`.
- Unbekannte Felder machen die ganze Nachricht ungültig.

**Name und Identität.** Der Bus verrät dem Host nicht, welches Plugin eine Nachricht geschickt hat. Der Host
merkt sich deshalb die Erklärung aus dem ersten `hello`:

- dasselbe `hello` noch einmal → Neustart; der Host schickt alle aktuellen `dash:want` erneut,
- ein *anderes* `hello` unter demselben Namen ohne `bye` dazwischen → **Konflikt**: Der Name wird gesperrt,
  Zugänge und Zustände verworfen, der Host schickt leere `dash:want` und nimmt nichts mehr an, bis ein
  `dash:bye` den Namen freigibt.

Folge für Autoren: Beim Entladen immer `dash:bye` senden. Eine neue Version, die ohne `bye` startet, landet im
Konflikt.

### `dash:accounts`

Nach jedem `hello` und nach jeder Änderung die **vollständige** Liste, ohne Geheimnisse:

```json
{
  "connector": "beispiel",
  "accounts": [
    {"id": "haus", "label": "Haus", "scope": "shared", "groups": [], "default": true},
    {"id": "technik", "label": "Technik", "scope": "shared", "groups": ["technik"], "default": false},
    {"id": "u-4f1c", "label": "Mein Zugang", "scope": "personal", "owner": "erika", "groups": [], "default": false}
  ]
}
```

Regeln (die Liste gilt ganz oder gar nicht):

- `id` eines gemeinsamen Zugangs: `^[a-z0-9][a-z0-9_-]{0,39}$`, nicht `me`, nicht `default`.
  `id` eines persönlichen Zugangs vergibt der Konnektor (`^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$`).
- Höchstens ein `default: true`; keine doppelten `id`; je `owner` höchstens ein persönlicher Zugang.
- Persönliche Zugänge haben `owner`, keine `groups` und nie `default: true`; gemeinsame haben kein `owner`.
- Persönliche Zugänge nur, wenn `account_schema.personal` wahr ist.
- **Eine ungültige Liste löscht die bisherige**: Der Host nutzt dann keinen Zugang dieses Konnektors mehr,
  bis eine gültige Liste kommt. So bleibt ein widerrufener Zugang nie aus Versehen in Benutzung.
- Konnektoren ohne `account_schema` müssen keine Liste senden; tun sie es, enthält sie nur `default`.

### Welcher Zugang gilt

Der Host wählt je Benutzer und Konnektor beim Öffnen eines Dashboards:

1. den eigenen persönlichen Zugang (`owner` = Benutzername),
2. einen gemeinsamen Zugang, der einer Gruppe des Benutzers zugewiesen ist (bei mehreren: kleinste `id`),
3. den gemeinsamen Standard,
4. keinen → die Karten zeigen „kein Zugang“.

Verlangt das Dashboard `connectors: {beispiel: {account: personal}}`, gilt nur Schritt 1. Ändert sich die
Liste, wählt der Host für alle offenen Dashboards neu. Der Browser erfährt nie eine Zugangs-ID, nur
`{connector, access: ok|missing|personal_required|unavailable, account_kind?, phase, error?}`
(`unavailable`: der Konnektor ist nicht geladen oder sein Name ist im Konflikt).

### `dash:want` (Host → Konnektor)

```json
{"connector": "beispiel", "account": "haus", "entities": ["light.kueche", "sensor.leistung"]}
```

Immer die vollständige Menge, die diese Instanz für den Zugang braucht. Bei einer nicht leeren Menge verbinden
(falls nicht schon verbunden) und `full` senden. Bei einer leeren Menge die Verbindung **60 s** halten
(Nachlauf) und dann trennen – aber erst, wenn auch kein Aufruf für den Zugang mehr läuft; der Nachlauf zählt ab
dem späteren der beiden Zeitpunkte. Höchstens 20 gleichzeitige Verbindungen je Instanz, darüber `phase: error`.
Ein persönlicher Zugang steht nur in `dash:want`, solange sein Besitzer ein Dashboard offen hat.

### `dash:status`

```json
{"connector": "beispiel", "account": "haus", "phase": "connected"}
{"connector": "beispiel", "account": "haus", "phase": "auth_failed", "error": "Token abgelehnt"}
```

`phase`: `idle`, `connecting`, `connected`, `auth_failed`, `error`. `error` ist ein kurzer Text (höchstens 200
Zeichen) und **geht bis in den Browser** – keine Adressen, Tokens oder internen Namen hineinschreiben.

### `dash:state`

```json
{"connector": "beispiel", "account": "haus", "full": true, "changes": {
  "light.kueche": {"s": "on", "a": {"brightness": 180, "friendly_name": "Küche"}, "lc": 1765000000},
  "sensor.leistung": {"s": "412", "a": {"unit_of_measurement": "W"}, "lc": 1765000100, "lu": 1765000160}
}}
{"connector": "beispiel", "account": "haus", "full": false, "changes": {"light.kueche": null}}
```

- Nach dem Verbinden zuerst `full: true` mit allen gewünschten Entities (fehlt eine, gilt sie als entfernt).
  Danach `full: false` mit Änderungen; `null` = Entity entfernt.
- Je Entity: `s` (String, ≤ 255), `a` (Attribute, Objekt), `lc`, optional `lu` (Epoch-Sekunden), optional
  `registry_id`. Andere Felder machen den Zustand ungültig.
- Nur Entities aus dem letzten `dash:want` senden; alles andere verwirft der Host. Ein Zugang, der nur für einen
  Aufruf verbunden ist (leere Menge), bekommt **keinen** `dash:state` – auch nicht für die geschaltete Entity.
  Kommt danach ein `dash:want`, folgt `full: true` wie nach einem Verbindungsaufbau.
- Höchstens alle 100 ms eine Nachricht je Konnektor, gebündelt.

### `dash:call` und `dash:query`

Der Host fragt mit `ctx.request(...)`; die Antwort geht an `dash:call_result` bzw. `dash:query_result` und
**muss `request_id` unverändert zurückgeben**:

```json
{"connector": "beispiel", "account": "haus", "request_id": "…", "entity_id": "light.kueche",
 "action": "turn_on", "data": {"brightness_pct": 40}, "user": "erika"}

{"request_id": "…", "ok": true, "result": null}
{"request_id": "…", "ok": false, "error": {"code": "forbidden", "message": "Kein Zugriff"}}
```

Bevor der Host eine Anfrage sendet, hat er geprüft: Zugang aufgelöst, Entity im Dashboard und schaltbar, Aktion
für die Domain erklärt, Parameter passend. `data` enthält nur geprüfte Werte. Der Host verlangt **nicht**, dass
der Zugang verbunden ist oder die Entity in `dash:want` steht: Ein Aufruf ist selbst Bedarf.

**Der Konnektor prüft trotzdem selbst noch einmal**, und zwar **bevor** er verbindet:

- der Zugang existiert (sonst z. B. `unknown_account`),
- bei einem persönlichen Zugang ist `owner` gleich `user` – sonst ablehnen (z. B. `forbidden`), ohne zu verbinden,
- die Entity-ID ist gültig, die Aktion ist erklärt und die Parameter passen zur eigenen Erklärung.

Danach:

1. Ist der Zugang nicht verbunden, verbinden (derselbe Weg wie bei `dash:want`, mit `dash:status`
   `connecting` → `connected`). Gelingt das nicht binnen **15 s**, ist die Verbindungsgrenze erreicht oder sind
   die Zugangsdaten abgelehnt worden, antworten mit `error.code` **`not_connected`** (und den Zustand mit
   `dash:status` melden: `error` bzw. `auth_failed`).
2. Den Aufruf ausführen und antworten. Die Entity muss **nicht** in `dash:want` stehen. Eine Entity, die der Dienst
   nicht kennt, darf der Konnektor mit einem eigenen Code ablehnen.
3. Ist die Menge aus `dash:want` leer und läuft kein weiterer Aufruf, beginnt der Nachlauf von 60 s.

Ablauf ohne Stream auf dieser Instanz:

```
Host (Instanz B, kein Stream)            Konnektor (Instanz B)
 │── dash:call {account: haus, …} ──────▶│  Prüfen; nicht verbunden → verbinden
 │◀──────────────────────── dash:status ───│  connecting → connected
 │◀──────────────────── dash:call_result ──│  ok (kein dash:state: niemand will die Entity hier)
 │                                          │  60 s Nachlauf, kein Aufruf mehr
 │◀──────────────────────── dash:status ───│  idle
```

`error.code`: `^[a-z0-9_]{1,40}$` (sonst macht der Host `error` daraus), `message` höchstens 200 Zeichen. Der Host
gibt `not_connected` als `503 not_connected` an den Browser weiter; jeder andere Code wird zu `502 rejected` mit
dem Code im Feld `detail` (der Host hat vorher geprüft, eine Ablehnung danach ist eine Unstimmigkeit).

**Was der Host aus dem zuletzt gemeldeten `phase` macht** (je Instanz, je Zugang):

| `phase` | Host |
|---|---|
| `connected` | sendet, wartet 10 s |
| keiner, `idle`, `connecting`, `error` | sendet, wartet 25 s (15 s Verbindungsaufbau + 10 s Aufruf) |
| `auth_failed`, jünger als 60 s | sendet **nicht**, antwortet `503 not_connected` (`detail: auth_failed`) |
| `auth_failed`, älter als 60 s | sendet wie bei `idle` – ein neuer Versuch |

So werden abgelehnte Zugangsdaten höchstens einmal je Minute und Instanz probiert (Dienste wie Home Assistant
sperren nach wiederholten Fehlanmeldungen die Adresse). Ein erneut gemeldetes `auth_failed` startet die Minute
neu. Sofort vergessen wird `auth_failed`, wenn der Konnektor für den Zugang ein anderes `phase` meldet, wenn er
neu startet (`hello`), wenn der Zugang aus `dash:accounts` verschwindet oder nach `dash:bye`. **Nach neuen
Zugangsdaten** meldet ein Konnektor deshalb `phase: idle` für den Zugang.

`dash:query` kennt genau diese `kind`-Werte, jeweils nur mit der passenden Fähigkeit:

| `kind` | `params` | `result` |
|---|---|---|
| `history` | `{entity_id, from, to}` – Epoch-Sekunden, höchstens 7 Tage | Liste von Objekten |
| `calendar` | `{entity_id, from, to}` – Epoch-Sekunden, höchstens 62 Tage; nur `calendar.*` | Liste von Objekten |
| `todo` | `{entity_id}`; nur `todo.*` | Liste von Objekten |
| `image` | `{entity_id}`; nur `image.*` | `{content_type, data}` – PNG, JPEG, GIF oder WebP, base64, höchstens 2 MiB; nie SVG |
| `registries` | `{}` | Objekt |
| `states` | `{entity_ids: [..]}` – 1 bis 50 gültige Entity-IDs, keine doppelt; Fähigkeit **`state`** | `{states: {<entity_id>: {s, lc?}}}` |

`registries` beantwortet der Host nur für Benutzer, die Dashboards bearbeiten dürfen: Die Antwort nennt alles, was
der Dienst kennt, nicht nur die Entities eines Dashboards.

#### `states` – der Zustand jetzt, ohne `dash:want`

`states` sendet nur der Host selbst (heute: die Fensterprüfung vor der Abwesenheitsfolge, `docs/api.md`
„Weg-Modus“); über `POST /dashboards/{id}/query` ist es nicht erreichbar. Es gehört zur Fähigkeit `state`: Wer
`state` erklärt, **muss** `states` beantworten. Ohne `state` sendet der Host es nie und wertet jede Entity als
unbekannt.

```json
{"connector": "beispiel", "account": "haus", "request_id": "…", "kind": "states",
 "params": {"entity_ids": ["binary_sensor.fenster_beispiel", "binary_sensor.tuer_beispiel"]}, "user": "erika"}

{"request_id": "…", "ok": true,
 "result": {"states": {"binary_sensor.fenster_beispiel": {"s": "off", "lc": 1790000000}}}}
```

Was du als Konnektor-Autor tun musst:

- Dieselben Prüfungen wie bei jeder Abfrage, **bevor** du verbindest: Zugang bekannt, persönlicher Zugang nur für
  seinen Besitzer, `params` genau `{entity_ids}`, 1–50 gültige IDs ohne Doppelte – sonst ablehnen (z. B.
  `bad_parameter`).
- Verbinden bei Bedarf wie bei jeder Abfrage (kein Eintrag in `dash:want` nötig), danach der übliche Nachlauf.
  Ein `states` erzeugt keinen `dash:state`.
- Nur angefragte IDs zurückgeben; `s` ist der Zustand als Text (≤ 255 Zeichen), `lc` optional (Epoch-Sekunden).
  **Keine Attribute** und keine weiteren Felder – ein Eintrag mit `a` macht die ganze Antwort ungültig.
- Kennst du eine Entity nicht, lass sie weg: Fehlt sie in der Antwort, gilt ihr Zustand als unbekannt.
  `unavailable`/`unknown` reichst du unverändert durch.

Der Host prüft jede genannte Entity einzeln gegen das Dashboard (eine fremde lehnt die ganze Abfrage ab), wirft
alles weg, was nicht angefragt war, und verwirft eine Antwort mit falschen Typen als `bad_reply`.

## Aktionen erklären – das Parameter-Vokabular

`actions` ist `{domain: {aktion: {parameter: spec}}}`. Eine `spec` hat genau diese Formen:

| `type` | Pflichtangaben | Optionale Angaben | Gültige Werte |
|---|---|---|---|
| `int` | `min`, `max` (ganze Zahlen) | `required` | ganze Zahl in `[min, max]` (auch `5.0`) |
| `float` | `min`, `max` | `required` | endliche Zahl in `[min, max]` |
| `bool` | – | `required` | `true` / `false` |
| `string` | `max_length` (1–1024) | `min_length`, `required` | Text ohne Steuerzeichen, Länge im Rahmen |
| `enum` | `options` (1–64 Texte, je ≤ 64 Zeichen) | `required` | einer der Werte |
| `rgb` | – | `required` | `[r, g, b]`, je 0–255 |

`required` ist standardmäßig `false`. Zahlen ohne Grenzen gibt es nicht. Jeder andere Schlüssel oder Typ macht
das ganze `hello` ungültig. Ein Aufruf mit unbekanntem Parameter wird abgelehnt.

## Grenzen

| Was | Grenze |
|---|---|
| Konnektoren je Instanz | 64 |
| Domains je Konnektor | 64 |
| Aktionen je Domain / Parameter je Aktion | 32 / 16 |
| Zugänge je Konnektor | 500 |
| Gruppen je Zugang | 64 (Namen ≤ 128 Zeichen) |
| Felder im `account_schema` | 32 |
| Entity-ID | `^[a-z][a-z0-9_]*\.[a-z0-9_]+$`, ≤ 255 Zeichen |
| Zustand `s` | ≤ 255 Zeichen |
| Attribute je Entity | ≤ 64 Schlüssel (≤ 64 Zeichen), Tiefe ≤ 4, ≤ 512 Werte, ≤ 16 384 Zeichen zusammen |
| Änderungen je `dash:state` | 2000 |
| Entities je Zugang (`dash:want`) | 2000 |
| Antwort auf `call`/`query` | Tiefe ≤ 8, ≤ 20 000 Werte, ≤ 512 KiB Text (Bilder: 2 MiB; `states`: 64 KiB) |
| Entities je `states` | 50 |
| Zeit für eine Antwort | 10 s bei verbundenem Zugang, sonst 25 s (davon 15 s für den Verbindungsaufbau) |
| Nachlauf nach leerer `dash:want`-Menge und letztem Aufruf | 60 s |

Was eine Grenze überschreitet, wird verworfen (der Host schreibt eine Zeile ins Log, höchstens eine pro Minute
und Art), nie gekürzt weitergegeben.

## Zugänge verwalten: die HTTP-Routen

Zugänge entstehen nicht über den Bus (dort stehen nie Geheimnisse), sondern über HTTP-Routen des Konnektor-Plugins.
Die Verwaltung von Extended Dashboards (Reiter „Zugänge", ab Host 0.5.0) ruft sie direkt im Browser des Benutzers
auf. Ein Konnektor **mit** `account_schema` bietet deshalb unter seiner Plugin-Basis `/api/plugins/<plugin-id>/`:

| Route | Antwort |
|---|---|
| `GET /accounts` | `{"accounts": [ … ]}`. Mit dem Recht `accounts.manage` je Zugang `id`, `label`, `scope`, `default`, `groups`, die nicht geheimen Felder des Schemas unter ihrem `key` und `has: {"<key>": true}` für jedes hinterlegte Geheimnis; ohne das Recht nur `id`, `label`, `scope`, `default`. Nie ein Geheimnis. |
| `PUT /accounts/{id}` | legt an (`201`) oder ändert (`200`). Körper: `label`, die Felder des Schemas unter ihrem `key`, `groups` (Liste), `default`. Ein Geheimnis, das fehlt, bleibt unverändert. Verlangt `accounts.manage`. |
| `DELETE /accounts/{id}` | löscht den Zugang samt Geheimnissen. Verlangt `accounts.manage`. |
| `POST /accounts/test` | nur bei `test: true`. Körper: Felder des Schemas, dazu optional `id` eines gespeicherten Zugangs, aus dem fehlende Werte kommen. Antwort `{"ok": true}` oder `{"ok": false, "error": "<code>"}` mit einem groben Code (`auth_failed`, `unreachable`, `not_<dienst>`, `rate_limited`), nie mit der Antwort des Dienstes. Verlangt `accounts.manage`. |

Regeln, auf die sich die Verwaltung verlässt:

- **ID:** `^[a-z0-9][a-z0-9_-]{0,39}$`, nicht `me` und nicht `default`.
- **Fehler:** `{"error": {"code", "message", "field"?}}`. `field` nennt das betroffene Feld (`label`, `groups`, ein
  `key` des Schemas); die Verwaltung zeigt `message` dort an. `403` heißt: Das Recht fehlt.
- **Recht:** `accounts.manage` als eigenes Recht des Plugins (`plugin:<plugin-id>:accounts.manage`).
- **Danach:** Nach jeder Änderung schickt der Konnektor `dash:accounts` (oben), damit der Host neu wählt.

**Woher der Host die Basis kennt.** Der Bus nennt das sendende Plugin nicht, und `dash:hello` bleibt unverändert.
Der Host leitet die Plugin-ID aus dem Konnektor-Namen ab: `lyndrix.connector.<connector>`. Er nennt die Routen in
`GET /connectors` (`accounts_api`, siehe `docs/api.md`) nur, wenn das Modulregister des Cores unter genau dieser ID
ein **aktives** Plugin der Art `connector` führt. Ein Konnektor, dessen Plugin-ID nicht zu seinem Namen passt,
arbeitet weiter, seine Zugänge erscheinen aber nicht in der Verwaltung (dort steht dann, dass kein Konnektor-Plugin
dafür antwortet). Der Host gibt mit `accounts_api` nichts frei: Das Recht prüft allein der Konnektor.

## Vertrauen

Plugins im Core sind vertrauenswürdiger Code, aber sie teilen sich einen Bus. Der Host schützt sich so:

- Jede Nachricht wird streng geprüft und als Kopie übernommen; kaputte Nachrichten lösen keine Ausnahme aus.
- Zustände landen nur im Speicher des genannten `(connector, account)` und nur für Entities, die diese Instanz
  angefordert hat. Ein Dashboard bekommt nur Zustände seines aufgelösten Zugangs.
- Persönliche Zugänge gehen nur an ihren Besitzer; Anfragen tragen `user`, und der Konnektor prüft selbst.

Was der Host **nicht** verhindern kann, weil der Bus den Absender nicht nennt: Ein Plugin, das ein `hello`
wortgleich kopiert, kann unter fremdem Namen Zustände senden oder als Erstes auf eine Anfrage antworten (es sieht
`request_id` auf dem Bus). Ebenso sieht jedes Plugin, das `dash:call` abonniert, Benutzername, Entity und
Parameter jeder Anfrage. Deshalb gehören nie Geheimnisse auf den Bus.

## Testen: die Prüf-Suite

`app/testing/` enthält einen Bus im Speicher mit dem Verhalten des Cores und eine Prüf-Suite, die den Host
spielt:

```python
import asyncio

from app.testing.bus import MemoryBus
from app.testing.connector_conformance import ConnectorConformance


def test_mein_konnektor_ist_konform():
    async def scenario():
        bus = MemoryBus()
        konnektor = MeinKonnektor(bus.context("mein-konnektor"))   # bekommt einen ctx wie im Core
        konnektor.start()
        report = await ConnectorConformance(
            bus,
            "beispiel",
            entities=["light.kueche", "sensor.leistung"],   # was es im Test-Dienst gibt
            stop=konnektor.stop,                              # erwartet danach dash:bye
            remove_entity=lambda account, entity: ...,         # optional: Entity im Dienst löschen
        ).run()
        report.assert_ok()

    asyncio.run(scenario())
```

Geprüft wird: `hello` nach `dash:discover`; `accounts` nach `hello`; keine Verbindung und kein Zustand ohne
Bedarf; ein Aufruf und eine Abfrage **ohne** `dash:want` gelingen, verbinden den Zugang (`phase: connected`) und
erzeugen keinen `dash:state`; ohne `dash:want` fällt der Zugang nach dem Nachlauf wieder ab (mit `linger`);
nach `dash:want` `phase: connected` und ein `full`-Zustand nur mit angeforderten Entities; `null`, wenn eine
Entity verschwindet (mit `remove_entity`); Ablehnung einer nicht erklärten Aktion, unbekannter Parameter und
eines fremden persönlichen Zugangs (Aufruf, Abfrage und `states`), ohne diesen Zugang zu verbinden; mit der
Fähigkeit `state`: `states` gelingt ohne `dash:want`, nennt nur angefragte IDs und lehnt mehr als 50 IDs und eine
ungültige ID ab; `not_connected` bei
erschöpfter Verbindungsgrenze (mit `connection_cap`); `request_id` in jeder Antwort; `dash:bye` beim Stoppen.

Für den Test den Nachlauf kurz einstellen und der Suite nennen, ebenso eine kleine Verbindungsgrenze mit
mindestens Grenze + 1 gemeinsamen Zugängen:

```python
konnektor = MeinKonnektor(ctx, linger_seconds=0.05, max_connections=1)   # Namen frei wählbar
report = await ConnectorConformance(bus, "beispiel", linger=0.05, connection_cap=1, ...).run()
```

Was sich nicht prüfen lässt (kein persönlicher Zugang, kein Stopp-Hook, kein `linger`, keine Grenze), steht im
Bericht als übersprungen. Die HTTP-Routen `/accounts` (siehe [Zugänge verwalten](#zugänge-verwalten-die-http-routen))
prüft die Suite noch nicht.
