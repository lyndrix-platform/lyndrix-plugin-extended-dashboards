# Konnektoren schreiben – der Bus-Vertrag

Ein **Konnektor** ist ein eigenes Lyndrix-Plugin (`kind: connector`, ID `lyndrix.connector.<name>`), das
Zustände aus einem Dienst (Home Assistant, Vikunja, eine Online-Prüfung …) an Extended Dashboards liefert und
Aktionen dorthin ausführt. Host und Konnektor sprechen nur über den Eventbus des Cores, innerhalb einer
Instanz. Diese Seite beschreibt, was der Host erwartet und was er prüft. Die Gegenseite im Host steckt in
`app/logic/connectors/`; ein vollständiges Beispiel ist der eingebaute Demo-Konnektor
(`app/logic/connectors/demo.py`), der nur über den Bus mit dem Host spricht.

> Stand: Die Laufzeit ist gebaut und getestet, aber noch nicht an Stream, Aktionen und Oberfläche
> angeschlossen (folgt im nächsten Paket). Das Format unten ist das, gegen das ihr heute testen könnt.

## Überblick

```
Host                                   Konnektor
 │── dash:discover {} ───────────────────▶│
 │◀────────────────────────── dash:hello ──│  Name, Domains, Fähigkeiten, Aktionen, account_schema
 │◀─────────────────────── dash:accounts ──│  Zugänge (nur Metadaten)
 │── dash:want {account, entities} ──────▶│  erst jetzt verbinden
 │◀──────────────────────── dash:status ───│  connecting → connected
 │◀───────────── dash:state (full: true) ──│  danach nur Änderungen, höchstens alle 100 ms
 │── dash:call / dash:query ─────────────▶│
 │◀─────────── dash:call_result / …_result │  request_id zurückgeben
 │── dash:want {entities: []} ───────────▶│  60 s später trennen
 │◀─────────────────────────── dash:bye ───│  beim Entladen
```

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

Immer die vollständige Menge, die diese Instanz für den Zugang braucht. Erst bei einer nicht leeren Menge
verbinden; bei einer leeren Menge 60 s warten und dann trennen. Höchstens 20 gleichzeitige Verbindungen je
Instanz, darüber `phase: error`. Ein persönlicher Zugang steht nur in `dash:want`, solange sein Besitzer ein
Dashboard offen hat.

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
- Nur Entities aus dem letzten `dash:want` senden; alles andere verwirft der Host.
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
für die Domain erklärt, Parameter passend, Zugang verbunden. `data` enthält nur geprüfte Werte. **Der Konnektor
prüft trotzdem selbst noch einmal**, mindestens:

- der Zugang existiert,
- bei einem persönlichen Zugang ist `owner` gleich `user` – sonst ablehnen,
- die Aktion ist erklärt und die Parameter passen zur eigenen Erklärung.

`error.code`: `^[a-z0-9_]{1,40}$` (sonst macht der Host `error` daraus), `message` höchstens 200 Zeichen.

`dash:query` kennt genau diese `kind`-Werte, jeweils nur mit der passenden Fähigkeit:

| `kind` | `params` | `result` |
|---|---|---|
| `history` | `{entity_id, from, to}` – Epoch-Sekunden, höchstens 7 Tage | Liste von Objekten |
| `calendar` | `{entity_id, from, to}` – Epoch-Sekunden, höchstens 62 Tage; nur `calendar.*` | Liste von Objekten |
| `todo` | `{entity_id}`; nur `todo.*` | Liste von Objekten |
| `image` | `{entity_id}`; nur `image.*` | `{content_type, data}` – PNG, JPEG, GIF oder WebP, base64, höchstens 2 MiB; nie SVG |
| `registries` | `{}` | Objekt |

`registries` beantwortet der Host nur für Benutzer, die Dashboards bearbeiten dürfen: Die Antwort nennt alles, was
der Dienst kennt, nicht nur die Entities eines Dashboards.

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
| Antwort auf `call`/`query` | Tiefe ≤ 8, ≤ 20 000 Werte, ≤ 512 KiB Text (Bilder: 2 MiB) |
| Zeit für eine Antwort | 10 s |

Was eine Grenze überschreitet, wird verworfen (der Host schreibt eine Zeile ins Log, höchstens eine pro Minute
und Art), nie gekürzt weitergegeben.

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

Geprüft wird: `hello` nach `dash:discover`; `accounts` nach `hello`; keine Verbindung und kein Zustand vor dem
ersten `dash:want`; danach `phase: connected` und ein `full`-Zustand nur mit angeforderten Entities; `null`,
wenn eine Entity verschwindet (mit `remove_entity`); Ablehnung einer nicht erklärten Aktion, unbekannter
Parameter und eines fremden persönlichen Zugangs; `request_id` in jeder Antwort; `dash:bye` beim Stoppen. Was
sich nicht prüfen lässt (kein persönlicher Zugang, kein Stopp-Hook), steht im Bericht als übersprungen. Die
HTTP-Routen `/accounts` prüft die Suite noch nicht; sie kommen mit dem Home-Assistant-Konnektor.
