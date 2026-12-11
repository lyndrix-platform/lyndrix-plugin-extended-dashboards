# Karten-Pakete schreiben – der Bus-Vertrag

Ein **Karten-Paket** ist ein eigenes Lyndrix-Plugin (`kind="card"`, ID `lyndrix.card.<name>`), das Extended
Dashboards um neue **Kartentypen** erweitert: ein Schema für die Konfiguration einer Karte (Server) und eine
Komponente, die sie zeichnet (Browser). Das Paket meldet seine Typen **selbst über den Eventbus** an; der Host liest
keine fremden Dateien. Diese Seite beschreibt, was der Host erwartet und was er prüft. Die Gegenseite im Host steckt
in `app/logic/cardpacks/`. Das Browser-Format der Karte selbst (das Bundle) steht in `CONTRACTS.md` §4.

## Überblick

```
Host                                      Karten-Paket
 │── dash:cards_discover {} ───────────────▶│  beim Start des Hosts und nach jedem Neuladen
 │◀───────────────────────────── dash:cards ─│  {plugin, version, cards}  – beim eigenen Start und als Antwort
 │         … prüft, trägt die Typen ein …    │
 │◀────────────────────────── dash:cards_bye ─│  {plugin}  – beim Stoppen
```

Alles läuft **innerhalb einer Instanz** (nie mit `cluster=True` senden; der Host verwirft, was von einer anderen
Instanz weitergereicht wurde). Jede Instanz hat dieselben Plugins geladen und meldet für sich; aus denselben
Paketen entsteht auf jeder Instanz denselben Katalog, unabhängig von der Reihenfolge der Anmeldungen.

## Aufbau eines Pakets

```
lyndrix-plugin-card-thermo/
├── entrypoint.py            # Manifest + Anmeldung am Bus
└── app/
    ├── cards.json           # die Kartentypen mit ihren Schemas – die einzige Quelle
    └── ui/
        ├── react/index.tsx  # setzt window.__lyndrix_plugin_lyndrix_card_thermo
        └── static/ui_bundle.js   # Build-Ergebnis (IIFE), vom Core ausgeliefert
```

### `app/cards.json`

```json
{
  "cards": {
    "thermostat": {
      "title": "Thermostat",
      "description": "Solltemperatur anzeigen und verstellen.",
      "attributes": ["temperature", "current_temperature"],
      "schema": {
        "type": "object",
        "properties": {
          "entity": {"type": "string", "x-entity": {"domains": ["climate"], "control": ["set_temperature"]}},
          "label": {"type": "string", "maxLength": 40}
        },
        "required": ["entity"],
        "additionalProperties": false
      }
    }
  }
}
```

Genau ein Schlüssel (`cards`); Features gibt es nur im Host. Jeder Eintrag hat `schema` und darf `attributes`,
`title`, `description` haben, **sonst nichts**. Der Schema-Dialekt, die gemeinsamen Kartenschlüssel (`id`, `at`,
`readonly`, …) und die Marker `x-entity` sind in `dashboard-format.md` beschrieben; für Pakete gilt exakt dasselbe wie
für die eingebauten Karten in `app/cards.json` des Hosts.

### `entrypoint.py` (das Mindeste)

```python
import asyncio
import copy
import json
from pathlib import Path

from core.api import ModuleManifest

PLUGIN_ID = "lyndrix.card.thermo"
CARDS_FILE = Path(__file__).parent / "app" / "cards.json"
_cards: dict = {}


def _read_cards() -> dict:
    return json.loads(CARDS_FILE.read_text(encoding="utf-8"))["cards"]

manifest = ModuleManifest(
    id=PLUGIN_ID,
    name="Thermo Cards",
    version="0.1.0",
    type="PLUGIN",
    kind="card",
    # Kein react_routes, kein ui_route: Ein Karten-Paket hat keine Seite und keinen Eintrag in der Seitenleiste.
    # react_ui=True sorgt nur dafür, dass die Übersicht es nicht als Dienst ohne Oberfläche auflistet.
    react_ui=True,
    # Das Paket braucht den Host; die Untergrenze setzt du auf die Version, die diesen Vertrag kennt.
    dependencies=[{"id": "lyndrix.plugin.extended_dashboards", "version_constraint": "*"}],
    permissions={
        "subscribe": ["dash:cards_discover"],
        "emit": ["dash:cards", "dash:cards_bye"],
    },
)


def _announce(ctx) -> None:
    if _cards:  # jede Meldung bekommt eine eigene Kopie: Alle Empfänger eines Ereignisses teilen sich ein Objekt
        ctx.emit("dash:cards", {"plugin": PLUGIN_ID, "version": manifest.version, "cards": copy.deepcopy(_cards)})


def setup(ctx):
    @ctx.subscribe("dash:cards_discover")
    def _on_discover(_payload):
        _announce(ctx)

    async def _load():  # Dateien nie auf der Ereignisschleife lesen, setup() darf nicht blockieren
        _cards.update(await asyncio.to_thread(_read_cards))
        _announce(ctx)  # der Host läuft meist schon; fragt er später, antwortet der Handler

    ctx.create_task(_load())


async def teardown(ctx):
    ctx.emit("dash:cards_bye", {"plugin": PLUGIN_ID})
```

**Antworte unbedingt auf `dash:cards_discover`.** Meldet sich das Paket aus `setup()`, ist es im Modul-Register des
Cores oft noch nicht „aktiv“; der Host lehnt die Anmeldung dann mit `plugin_not_active` ab und fragt nach 1, 3, 8 und
20 Sekunden erneut (`dash:cards_discover`). Diese Antwort ist es, die dann gilt.

### Das Bundle

Der Browser lädt `/api/plugins/<id>/static/ui_bundle.js` – nur dann, wenn das gerade gezeigte Dashboard eine Karte
dieses Pakets enthält. Das Bundle legt seine Karten in sein Global, dessen Name aus der Plugin-ID entsteht (jedes
Zeichen außer Buchstaben und Ziffern wird `_`):

```ts
window.__lyndrix_plugin_lyndrix_card_thermo = {
  cards: {
    thermostat: {
      component: ThermostatCard,   // React-Karte (nutzt das React der Shell) – oder: element: 'thermo-card'
      schema,                      // dasselbe Schema wie in app/cards.json
      attributes: ['temperature'], // zusätzlich benötigte Attribute
      size: (config) => ({ columns: 4, rows: 3 }),   // Raster: 12 Spalten, Zeile 56 px
    },
  },
}
```

Die Typnamen im Bundle und in `cards.json` müssen übereinstimmen; maßgeblich für den Server ist `cards.json`.

Regeln der Dashboard-Seite (ab Host 0.4.0):

- **Ein Paket bringt seine Karten nur über dieses Global.** Die Seite liest es einmal, nachdem sie das Bundle
  geladen hat, und übernimmt daraus genau die Typen, die der Server diesem Paket zuordnet (`GET /cards`) – mit
  Schema und Attributen des Servers. Weitere Einträge im Global werden übergangen.
- **`window.__lyndrix_dashboard.registerCard(type, definition)` ist kein Weg für Karten-Pakete.** Der Aufruf
  ersetzt nie einen Namen, der vergeben ist: einen registrierten Typ, einen eingebauten Typ oder einen Typ, den
  der Server einem Paket zuordnet. Er wird dann mit einer Warnung in der Konsole abgelehnt, gleich wann er kommt.
- **Ein Bundle wird je geöffneter Seite einmal geladen** (`…/ui_bundle.js?v=<version>`). Eine neue Version eines
  Pakets gilt in einer offenen Seite erst nach dem Neuladen der Seite. Schlägt das Laden fehl, versucht es die
  Seite beim nächsten Öffnen eines Dashboards erneut; bis dahin zeigt die Zelle der Karte einen Platzhalter.

## Nachrichten

### `dash:cards_discover` (Host → Pakete)

`{}`. Beim Start des Hosts und nach jedem Neuladen des Host-Plugins; außerdem nach einem `dash:cards_bye`, dessen
Plugin nach Ablauf der Frist noch aktiv ist (siehe „Abmelden“), und in den Wiederholungen nach `plugin_not_active`.

### `dash:cards` (Paket → Host)

```json
{
  "plugin": "lyndrix.card.thermo",
  "version": "0.1.0",
  "cards": {
    "thermostat": {"schema": {"…": "…"}, "attributes": ["temperature"], "title": "Thermostat", "description": "…"}
  }
}
```

Genau diese drei Schlüssel; `cards` ist der Inhalt von `app/cards.json`. Meldet sich dasselbe Paket erneut, ersetzt
die neue Liste die alte **als Ganzes** (so kommt ein Upgrade an); eine unveränderte Meldung ändert nichts. Eine
Meldung wird **ganz angenommen oder ganz abgelehnt**, nie halb; bei einer Ablehnung bleibt der bisherige Stand des
Pakets.

### `dash:cards_bye` (Paket → Host)

`{"plugin": "lyndrix.card.thermo"}`. Beim Stoppen.

## Grenzen

| Was | Grenze |
|---|---|
| `plugin` | `^lyndrix\.card\.[a-z][a-z0-9_]{0,47}$` |
| `version` | kurzer String, `^[0-9A-Za-z][0-9A-Za-z.+_-]{0,31}$` |
| Kartentypen je Paket | 1–50 |
| Typname | Kleinbuchstaben, Ziffern und `-`, mit Buchstabe beginnend, höchstens 40 Zeichen |
| Nachricht | höchstens 256 KiB (kompaktes JSON), höchstens 60 000 Werte, 24 Ebenen Tiefe |
| Pakete | höchstens 20 |
| `title`, `description` | höchstens 500 Zeichen |
| Schemas | wie `app/cards.json` des Hosts (`vet_schema`, Tiefe 16, 2000 Knoten, …) |
| Frist nach `dash:cards_bye` | 60 Sekunden |

## Ablehnungen

Der Host lehnt ab und merkt sich das Problem beim Paket (`GET /cards` → `packs[].problems`, bis zu 5 je Paket, die
Meldung nennt nie mehr aus der Nachricht als die Typnamen):

| Code | Grund |
|---|---|
| `bad_payload` | kein Objekt, von einer anderen Instanz weitergereicht, andere Schlüssel als `plugin`, `version`, `cards`, kein reines JSON oder zu tief verschachtelt |
| `bad_plugin` | `plugin` passt nicht zu `lyndrix.card.<name>` |
| `no_module_registry` | der Core kennt `module_registry` nicht – der Host kann das Plugin nicht prüfen und lehnt **alles** ab |
| `plugin_not_active` | das Plugin ist im Core nicht geladen oder nicht aktiv |
| `plugin_not_card` | das Plugin ist nicht von der Art `card` |
| `too_large` | Nachricht über 256 KiB oder mehr als 60 000 Werte |
| `bad_version` | `version` fehlt oder hat die falsche Form |
| `bad_cards` | `cards` ist kein Objekt oder leer |
| `too_many_cards` | mehr als 50 Typen |
| `bad_type_name` | ein Typname verstößt gegen die Namensregel |
| `bad_entry` | ein Eintrag ist kein Objekt, hat andere Schlüssel als `schema`, `attributes`, `title`, `description` oder kein `schema` |
| `bad_schema` | ein Schema, `title`, `description` oder `attributes` besteht die Prüfung des Hosts nicht (die Meldung nennt Pfad und Grund, gekürzt) |
| `type_taken` | der Typname gehört einer eingebauten Karte oder einem früher angemeldeten Paket (der Erste gewinnt) |
| `too_many_packs` | schon 20 Pakete angemeldet |

Ein Paket, das nur abgelehnt wurde, steht in `packs` mit `state: "refused"`. Nachrichten ohne gültige Plugin-ID stehen
dort unter `plugin: null`. Der Host führt höchstens 20 solche Einträge.

## Abmelden, Neuladen, Fehlen

- **Nach `dash:cards_bye`** behält der Host die Typen des Pakets noch **60 Sekunden** (`state: "leaving"`). Lädt
  das Plugin in dieser Zeit neu und meldet sich wieder, ersetzt die neue Meldung die alte nahtlos; kein Dashboard
  merkt etwas.
- **Der Host prüft alle paar Sekunden**, ob die Plugins seiner Pakete noch aktive Karten-Plugins sind. Ist eines weg
  (ohne `dash:cards_bye`, etwa nach einem Absturz oder weil es deaktiviert wurde), beginnt dieselbe Frist. Kommt es
  zurück, ohne dass es das Wort „bye“ gab, ist es wieder `active`.
- **Ein `dash:cards_bye` gilt nur, wenn das Plugin wirklich weg ist.** Der Bus sagt nicht, wer eine Nachricht
  sendet; ist das Plugin nach Ablauf der Frist noch ein aktives Karten-Plugin, fragt der Host einmal nach
  (`dash:cards_discover`) und wartet weitere 10 Sekunden auf die Antwort, bevor er die Typen entfernt.
- **Nach der Frist** sind die Typen des Pakets weg, ihre **Namen** bleiben als Erinnerung (siehe unten). Ein
  Dashboard, das einen solchen Typ benutzt, bleibt **als Ganzes gültig**: die Karte wird weggelassen und beim
  Dokument steht die Warnung `card_pack_missing` (`GET /documents`, Problem `card_pack_missing`); der Rest wird
  ausgeliefert. Der Browser bekommt die Karte nicht und keinen Platzhalter-Eintrag.
- **Ein Typ, den es nie gab**, bleibt der Fehler `unknown_type`: Das Dokument ist dann ungültig und das Dashboard
  wird nicht ausgeliefert.

### Die Erinnerung über einen Neustart

Damit ein Neustart des Cores (in einem Cluster nacheinander auf jeder Instanz) keine Dashboards wegnimmt, merkt
sich der Host, welche Typen ein Paket je gebracht hat – **nur die Namen**, nicht die Schemas:

- **Wo:** in der gemeinsamen Datenbank, in der Schlüssel-Wert-Tabelle des Plugins (`extended_dashboards_meta`),
  Schlüssel `card_pack_types`, Wert `{"v": 1, "packs": {"<plugin>": ["<typ>", …]}}`. Höchstens 1000 Typen und 40
  Plugins (die ältesten fallen zuerst heraus); der Wert bleibt weit unter 64 KB.
- **Geschrieben** wird nach einer angenommenen Anmeldung, wenn sich die Erinnerung geändert hat, abseits der
  Ereignisschleife und wiederholbar; schlägt es fehl, versucht der Host es nach 30 Sekunden erneut. Vor dem ersten
  erfolgreichen Lesen schreibt der Host nie. Gleichzeitige Schreiber verschiedener Instanzen sind kein Problem: Wer
  zuletzt schreibt, gewinnt, und gleiche Plugins ergeben dieselbe Erinnerung.
- **Gelesen** wird beim Start, bevor der Katalog das erste Mal aufgebaut wird. Ist die Datenbank noch nicht bereit
  oder schlägt das Lesen fehl, steht eine Zeile im Log, der Start geht weiter (dann gilt das Verhalten ohne
  Erinnerung) und der Host liest später erneut (2, 5, 15, dann alle 60 Sekunden, und sobald die Datenbank
  meldet, dass sie bereit ist); danach wird der Katalog neu aufgebaut. Ein unlesbarer Wert zählt als leer und wird
  beim nächsten Schreiben ersetzt.
- **Nur eine Erinnerung:** Sie macht nie eine Karte gültig oder schaltbar (es gibt kein Schema), sie verwandelt nur
  `unknown_type` in `card_pack_missing`, genau für diesen Typnamen. Eine Anmeldung ersetzt sie sofort durch die
  echte Karte; was dieser Prozess gehört hat, gilt vor der Datenbank. Der Name einer eingebauten Karte wird nie
  überdeckt. Übernimmt ein anderes Paket einen Typnamen, verschwindet er aus der Erinnerung des alten Pakets.
- **Aufräumen:** Einträge werden **nicht** automatisch gelöscht, auch nicht für Plugins, die nicht mehr installiert
  sind: Ob ein Plugin „nicht mehr installiert“ oder nur gerade nicht geladen ist, kann der Host über das
  Modul-Register nicht verlässlich sagen. Ein deinstalliertes Paket bleibt deshalb als `state: "missing"` in
  `packs` sichtbar, und seine Karten bleiben Warnungen, bis die Dashboards sie nicht mehr nennen und die Erinnerung
  durch die Grenzen verdrängt wird, oder der Schlüssel in der Tabelle gelöscht wird.

Was ein Typ je nach Zustand bewirkt:

| Zustand des Typs | Karte im Dashboard | Dokument |
|---|---|---|
| nie gesehen | – | `unknown_type`, ungültig, nicht ausgeliefert |
| erinnert, Paket fehlt (`missing`) | weggelassen | gültig, Warnung `card_pack_missing` |
| Paket verlässt (`leaving`, Frist läuft) | vollständig | gültig |
| Paket angemeldet (`active`) | vollständig | gültig |

## Vertrauen

**Ein Karten-Paket zu installieren ist eine Vertrauensentscheidung des Administrators.** Sein JavaScript läuft in
der Dashboard-Seite, mit den Rechten des angemeldeten Benutzers, und sein Schema kann über `x-entity` mit `control`
das **Schalten** von Entities erlauben (`GET /cards` zeigt es je Typ als `control: true`). Der Host prüft, dass das
Schema im Dialekt bleibt und dass die Anmeldung von einem aktiven Plugin der Art `card` kommt; er prüft **nicht**, was
das JavaScript tut. Der Bus nennt dem Host nicht den Absender; deshalb ist die einzige Zusicherung, dass irgendein
aktives Karten-Plugin diese Plugin-ID trägt. Ein Typname gehört dem ersten, der ihn anmeldet.

**Ein Karten-Paket ist voll vertrauenswürdiger Code.** Es läuft im selben JavaScript-Kontext wie die Shell und die
eingebauten Karten; weder Schema noch `x-entity` grenzen das ein. Auf einem Tablet mit der Karte `pin` kann es die
PIN-Eingabe und den Sprach-Socket samt Ticket mitlesen und selbst Nachrichten darauf senden. Das gilt ebenso für
jedes andere Plugin-Bundle in der Shell.

Was das am echten Core heißt (ausprobiert): Meldet ein Karten-Plugin unter der ID eines **anderen** aktiven
Karten-Plugins an, ersetzt es dessen Typen – der Host kann die beiden nicht unterscheiden. Meldet es sich wieder ab,
fragt der Host nach der Wartezeit neu, und das echte Paket ist nach gut einer Minute zurück. Und: Startet ein fremdes
Paket mit demselben Typnamen zuerst, gehört der Name ihm, das spätere wird mit `type_taken` abgelehnt. Beides
zeigt `GET /cards` unter `packs`. Installiere deshalb nur Karten-Pakete, deren Herkunft du kennst.

Rechte funktionieren wie bei eingebauten Karten: Der Server leitet aus dem Schema ab, welche Entities eine Karte
braucht und ob sie geschaltet werden dürfen; wer nicht schalten darf, kann es auch über eine Paket-Karte nicht.

**Das Verzeichnis `app/ui/static/` bindet der Core immer ein** (`/api/plugins/<id>/static/`), unabhängig von
`react_ui`. Das gebaute Bundle gehört ins Repository: Der Installer lädt das Archiv des Tags und baut nichts.

**`attributes` brauchst du nur für Attribute, die der Host nicht ohnehin liefert.** Immer dabei sind
`friendly_name`, `device_class`, `unit_of_measurement`, `supported_features` und `icon`.

## Testen

Aus einem Checkout des Hosts neben deinem Paket. Zwei Dinge musst du dabei lösen – das Karten-Paket
`lyndrix-card-energy` zeigt in `tests/support/` einen Lader, den du übernehmen kannst:

- Der Host ist selbst ein Paket namens `app`, dein Paket auch. Lade den Host deshalb unter einem anderen Namen
  (Alias-Lader), statt ihn einfach auf den `PYTHONPATH` zu legen.
- Die Hilfen importieren Teile des Hosts, die `core.api` erwarten. Ohne Core auf dem Pfad brauchst du einen kleinen
  Platzhalter für `core.api` (so machen es auch die Tests des Hosts, `tests/core_stub.py`).

```python
from app.testing.card_pack import CardPackHarness, check_cards_file

CARDS_FILE = "app/cards.json"
PLUGIN = "lyndrix.card.thermo"


def test_cards_file_passes_the_hosts_vetting():
    assert check_cards_file(CARDS_FILE) == []          # dieselbe Prüfung wie im Host; Liste der Probleme


def test_the_host_takes_it_and_a_dashboard_can_use_it():
    harness = CardPackHarness()
    pack = harness.announce_file(PLUGIN, CARDS_FILE, version="0.1.0")
    assert pack["state"] == "active" and pack["problems"] == []
    assert harness.cards()["thermostat"] == {"plugin": PLUGIN, "control": True}
    result = harness.validate_dashboard(
        "id: t\ntitle: T\ndefaults: {connector: demo}\n"
        "views:\n  - id: m\n    title: M\n    cards:\n      - {type: thermostat, entity: climate.wohnzimmer}\n"
    )
    assert result.errors == []
```

`check_cards_file(path)` liefert die Probleme als Liste von Texten (`[]` = der Host nähme die Datei). Es prüft die
Form der Datei, die Grenzen des Protokolls und die Namen der eingebauten Karten; Kollisionen mit anderen Paketen
zeigen sich erst zur Laufzeit.

`CardPackHarness` ist ein echtes Karten-Register des Hosts auf einem `MemoryBus` (`harness.bus`); es braucht keinen
laufenden Core und keine Datenbank:

- `announce(plugin, cards, version=…)` / `announce_file(plugin, path)` senden eine Anmeldung und geben die Sicht des
  Hosts auf dieses Paket zurück (`{plugin, version, types, state, problems}`);
- `start()` lässt den Host `dash:cards_discover` senden – so prüfst du den `entrypoint.py` deines Pakets gegen
  `harness.bus.context("thermo")`;
- `bye(plugin)`, `packs`, `cards()`, `registry`, `validate_dashboard(text)`.

Plugins, die das Harness nicht kennt, gelten als aktive Karten-Plugins (`auto_register=True`); mit
`CardPackHarness({"lyndrix.card.x": "app"}, auto_register=False)` prüfst du die Ablehnungen `plugin_not_card` und
`plugin_not_active`. Nicht geprüft werden kann ohne Core, ob das Plugin zum Zeitpunkt der Meldung schon „aktiv“ ist.
