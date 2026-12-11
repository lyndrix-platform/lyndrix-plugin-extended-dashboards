# Dashboard-Format

Ein Dashboard ist **eine YAML-Datei**. Dieses Dokument beschreibt das Format, die eingebauten Karten und Features,
die Datei `access.yaml` und die Umstellung vom alten Wand-Format. Die Prüfung liegt in `app/model/` (siehe
„Für Entwickler“ am Ende); die Kartenschemas stehen in `app/cards.json`, die Tabellen unten werden daraus
erzeugt.

## Ein Beispiel

```yaml
id: technik                    # a-z, 0-9, - und _, höchstens 48 Zeichen
title: Technik
icon: dns
access:
  view: dash.technik.view      # fehlt der Block: jeder mit Leserecht auf das Plugin
  control: dash.technik.control
defaults:
  connector: ha                # gilt für Entity-IDs ohne Präfix
connectors:
  ha: { account: personal }    # verlangt den eigenen Zugang des Benutzers
layout: { type: grid }
nav: true
views:
  - id: main
    title: Übersicht
    header:
      - type: clock
    cards:
      - type: room
        id: wohnzimmer
        name: Wohnzimmer
        light: light.livingroom_all
        confirm: true
      - type: sensor
        entity: checks/binary_sensor.node1_online
        at: { column: 1, row: 3, columns: 6, rows: 4 }
```

Ein vollständiges Beispiel für ein Wand-Tablet (Bühne, alle Karten und Features) steht in
`examples/dashboard.wall.yaml`, ein Rechte-Beispiel in `examples/access.example.yaml`.

## Das Dokument

| Schlüssel | Pflicht | Bedeutung |
|---|---|---|
| `id` | ja | Kennung des Dashboards: `[a-z0-9][a-z0-9_-]{0,47}`. |
| `title` | ja | Titel, 1–80 Zeichen. |
| `icon` | | Material-Symbol, Standard `dashboard`. |
| `nav` | | Eigener Eintrag in der Seitenleiste, Standard `true`. Nur für Dashboards ohne `access.view`, siehe [API, Navigation](api.md#navigation). |
| `access` | | `view` und `control`: lokale Rechte-IDs (siehe unten). |
| `defaults` | | `connector`: Konnektor für Entity-IDs ohne Präfix. |
| `connectors` | | je Konnektor `account: personal` verlangt den eigenen Zugang des Benutzers. |
| `layout` | | `type: grid` (12 Spalten, scrollt; Standard) oder `stage` (feste Bühne, skaliert). Nur bei `stage` sind `width` und `height` erlaubt (Standard 1280 × 800). |
| `readonly`, `confirm` | | gelten für alle Karten des Dashboards. |
| `features` | | Verhalten, das keine Karte ist: `night`, `safety`, `away`, `guests`. |
| `views` | ja | Ansichten, mindestens eine, höchstens 20. |

Unbekannte Schlüssel, unbekannte Kartentypen und unbekannte Features sind Fehler. Jeder Fehler nennt Pfad, Zeile,
Spalte, Text und einen stabilen Code (siehe „Fehler“).

### Ansichten und Bereiche

Eine Ansicht hat `id` (wie die Dashboard-`id`), `title`, optional `icon`, `access`, `readonly`, `confirm` und bis zu
drei **Bereiche**, jeweils eine Liste von Karten:

- `header` – Kopfzeile,
- `cards` – Hauptbereich,
- `side` – Seitenstreifen.

Eine Ansicht mit eigenem `access.view` fehlt für Benutzer ohne dieses Recht ganz, samt ihren Entities. Die
Ansichten-IDs sind eindeutig. Höchstens 100 Karten je Bereich und 500 je Dashboard.

### Karten

Jede Karte hat `type` und kann diese **gemeinsamen Schlüssel** nutzen, ohne sie zu deklarieren:

| Schlüssel | Bedeutung |
|---|---|
| `type` | Kartentyp (Pflicht). |
| `id` | Kennung der Karte, `[a-z0-9][a-z0-9_-]{0,47}`, in der Ansicht eindeutig. Tablets merken ihre Reihenfolge darüber; Timer, Hinweise und Rauchmelder verweisen über die `id` einer `room`-Karte auf einen Raum. |
| `name` | Anzeigename, höchstens 100 Zeichen (der Raum macht ihn zur Pflicht). |
| `readonly` | wird angezeigt, aber nicht geschaltet. |
| `confirm` | schaltet erst nach Rückfrage. |
| `hidden` | gehört nicht auf den Standardbildschirm; erscheint nur, wo die Reihenfolge eines Tablets sie nennt. Ihre Entities zählen trotzdem zu den erlaubten. |
| `at` | Platz im 12-Spalten-Raster: `column`, `row`, `columns`, `rows`. `column + columns - 1` darf 12 nicht übersteigen. |

**Karten-IDs.** Fehlt die `id`, bildet der Host sie aus Typ und Position: `<typ>-<n>`, wobei `n` die 1-basierte
Position unter allen Karten der Ansicht ist (erst `header`, dann `cards`, dann `side`, jeweils in Dateireihenfolge).
Ist der Name schon vergeben, zählt `n` hoch. Die Regel ist deterministisch, aber nicht stabil gegenüber Umordnen –
wer sich auf eine ID verlässt, schreibt sie hin.

**`readonly` und `confirm`** gibt es am Dashboard, an der Ansicht und an der Karte; die strengste Regel gilt (eine
Karte kann ein `readonly` des Dashboards nicht aufheben). Das Modell liefert den wirksamen Wert je Karte.

**Entity-Referenzen** haben die Form `domain.object_id` oder `<konnektor>/<domain.object_id>`, klein geschrieben.
Ohne Präfix gilt `defaults.connector`; fehlt der, ist eine Referenz ohne Präfix ein Fehler. Intern und im Browser
steht immer die qualifizierte Form (`ha/light.kitchen`). Welche Felder Entity-Referenzen sind, steht im Schema der
Karte (`x-entity`), nicht im Code.

### Features

Dashboard-weit, optional, jedes mit eigenem Schema. Ihre Entities zählen zu den erlaubten des ganzen Dashboards.

| Feature | Zweck |
|---|---|
| `night` | Nachtanzeige des Wandtablets (Hilfsschalter, Hausmodus oder Uhrzeitfenster). `start` und `end` nur zusammen; `system_modes` müssen Optionen einer `mode-select`-Karte sein. |
| `safety` | Rauchmelder, offene Fenster und Türen, Alarmanlage (`alarm`). `smoke[].room` muss die `id` einer `room`-Karte in einer Ansicht ohne eigenes `access.view` sein (Funktionen gehen an alle, die das Dashboard sehen). |
| `away` | Abwesenheitsfolge („Alle weg“): feste Liste von Aktionen. |
| `guests` | Gäste-Popup: QR-Codes aus Image-Entities und ein Text. |

## Eingebaute Karten

| Karte | Zweck |
|---|---|
| `clock` | Uhr und Datum der Kopfzeile. |
| `weather` | Aktuelles Wetter mit Symbol und Temperatur. |
| `mode-select` | Hausmodus aus einem Select-Helfer, dazu Schalter (`modes`) daneben. |
| `people` | Wer ist zu Hause; öffnet die Hausübersicht. |
| `notices` | Neuester Hinweis einer Automatisierung samt Liste. |
| `jarvis` | Zustand des Sprachassistenten und letzter Wortwechsel. |
| `pin` | Sprachassistenten des Tablets per PIN für kurze Zeit freigeben, sprechen, bestätigen, sperren (siehe README, „PIN-Freigabe“). |
| `timer` | Laufende Timer mit Voreinstellungen. |
| `room` | Raumkachel mit Licht, Anwesenheit, Temperatur; das Popup hat Lichter, Schalter, Szenen, Rollläden, Medien, Sensoren, Klima. |
| `all-lights` | Alle Lichter des Hauses auf einmal, optional Lichtgruppen als Chips. |
| `covers` | Alle Rollläden auf einmal; das Popup zeigt die Rollläden aller Räume. |
| `quick` | Schnellzugriff auf Szenen der Räume, Medien-Popup, Gäste und „Alle weg“ – für das, was das Dashboard davon hat. |
| `light` | Eine Lampe mit Helligkeit und Farbe. |
| `entities` | Titelliste von Entities mit ihren Werten. |
| `sensor` | Ein Sensorwert mit Einheit. |
| `media` | Wiedergabe und Steuerung einer Liste von Playern. |
| `energy` | Leistung, Preis, Monatsverbrauch und -kosten. |
| `devices` | Schnellschalter für einzelne Geräte. |
| `vacuum` | Saugroboter mit „Alle starten“ und „Alle zur Station“. |
| `calendar` | Termine von bis zu sechs Kalendern, optional mit der nächsten Müllabfuhr. |
| `tasks` | Offene Aufgaben aus bis zu vier To-do-Listen. |
| `checks` | Online-Prüfung von Servern (`nodes`) und Anwendungen (`apps`); der Host ruft die URLs ab. |
| `pipeline` | Aufgaben in den Jarvis-Spalten einer Vikunja-Ansicht. |

`light`, `sensor` und `entities` sind allgemein gehaltene Bausteine für neue Dashboards; `entities` trägt im
umgewandelten Wand-Dashboard auch die Wertegruppen der Admin-Ansicht.

**`device_class` an einer Zeile von `entities`** ändert nur die Anzeige: Die Zeile zeigt die Entity mit der
angegebenen Geräteklasse statt ihrer eigenen (Wortlaut, Farbe, Standard-Symbol). Gedacht ist das für
Binärsensoren ohne Klasse, die sonst nur „an/aus“ zeigen. Bekannt sind die üblichen Klassen von Home Assistant,
zum Beispiel `problem` (an = „Problem“, aus = „in Ordnung“), `connectivity` (an = „verbunden“, aus = „getrennt“),
`door`, `window`, `motion`, `smoke`, `moisture`, `battery`. Dazu kommt ein Wert, den es nur hier gibt:
`healthy` (an = „in Ordnung“, aus = „Problem“) für Sensoren, bei denen „an“ der gute Zustand ist. Eine Klasse,
die die Oberfläche nicht kennt, wirkt wie keine Klasse. Auf Rechte, Aktionen und den Zustand selbst hat das
Feld keinen Einfluss.

```yaml
- type: entities
  title: Technik
  entities:
    - entity: binary_sensor.example_pool_ok
      name: Pool
      device_class: healthy
```

Die Tabellen zeigen jedes Feld mit Typ, Pflicht und Grenzen; unbekannte Schlüssel sind überall Fehler. Felder
vom Typ „Entity“ sind Entity-Referenzen (in Klammern die erlaubten Domains).

<!-- cards:begin (generiert von scripts/card_reference.py) -->

### Karten

#### Karte `all-lights`

Zusätzliche Attribute für den Browser: brightness, color_temp_kelvin, rgb_color, color_mode, supported_color_modes.

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `entity` | Entity (light), schaltbar |  |  |
| `light_groups` | Liste von Objekten |  | höchstens 4 Einträge |
| `light_groups[].entity` | Entity (light), schaltbar | ja |  |
| `light_groups[].name` | Text |  | höchstens 60 Zeichen |
| `light_groups[].icon` | Text |  | höchstens 48 Zeichen |
| `light_groups[].actions` | Liste (Text) |  | höchstens 16 Einträge |
| `light_groups[].attributes` | Liste (Text) |  | höchstens 8 Einträge |

#### Karte `calendar`

Zusätzliche Attribute für den Browser: message, start_time, end_time, all_day.

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `entities` | Liste von Entities (calendar) |  | höchstens 6 Einträge |
| `days` | Ganzzahl |  | 1–14; Standard: `7` |
| `waste` | Entity (sensor) |  |  |

#### Karte `checks`

Zusätzliche Attribute für den Browser: keine.

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `nodes` | Liste von Objekten |  | höchstens 8 Einträge |
| `nodes[].name` | Text | ja | 1–40 Zeichen |
| `nodes[].url` | Text | ja | höchstens 200 Zeichen; nur der Host; Muster `^https?://[^\s/?#]+(/[^\s]*)?$` |
| `nodes[].icon` | Text |  | höchstens 48 Zeichen; Standard: `dns` |
| `nodes[].temperature` | Entity (sensor) |  |  |
| `apps` | Liste von Objekten |  | höchstens 16 Einträge |
| `apps[].name` | Text | ja | 1–40 Zeichen |
| `apps[].url` | Text | ja | höchstens 200 Zeichen; nur der Host; Muster `^https?://[^\s/?#]+(/[^\s]*)?$` |
| `apps[].icon` | Text |  | höchstens 48 Zeichen; Standard: `dns` |
| `apps[].temperature` | Entity (sensor) |  |  |

#### Karte `clock`

Zusätzliche Attribute für den Browser: keine.

Keine eigenen Felder.

#### Karte `covers`

Zusätzliche Attribute für den Browser: current_position.

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `entity` | Entity (cover), schaltbar | ja |  |

#### Karte `devices`

Zusätzliche Attribute für den Browser: keine.

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `devices` | Liste von Objekten | ja | höchstens 4 Einträge |
| `devices[].entity` | Entity (switch, light, input_boolean), schaltbar | ja |  |
| `devices[].name` | Text |  | höchstens 60 Zeichen |
| `devices[].icon` | Text |  | höchstens 48 Zeichen |
| `devices[].actions` | Liste (Text) |  | höchstens 16 Einträge |
| `devices[].attributes` | Liste (Text) |  | höchstens 8 Einträge |

#### Karte `energy`

Zusätzliche Attribute für den Browser: keine.

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `power` | Entity (sensor) |  |  |
| `price` | Entity (sensor) |  |  |
| `month_energy` | Entity (sensor) |  |  |
| `month_cost` | Entity (sensor) |  |  |

#### Karte `entities`

Zusätzliche Attribute für den Browser: keine.

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `title` | Text |  | höchstens 40 Zeichen |
| `icon` | Text |  | höchstens 48 Zeichen; Standard: `monitoring` |
| `entities` | Liste von Objekten | ja | höchstens 24 Einträge |
| `entities[].entity` | Entity | ja |  |
| `entities[].name` | Text |  | höchstens 60 Zeichen |
| `entities[].icon` | Text |  | höchstens 48 Zeichen |
| `entities[].actions` | Liste (Text) |  | höchstens 16 Einträge |
| `entities[].attributes` | Liste (Text) |  | höchstens 8 Einträge |
| `entities[].device_class` | Text |  | Muster `^[a-z][a-z0-9_]{0,31}$` |

#### Karte `jarvis`

Zusätzliche Attribute für den Browser: keine.

Keine eigenen Felder.

#### Karte `light`

Zusätzliche Attribute für den Browser: brightness, color_temp_kelvin, rgb_color, color_mode, supported_color_modes.

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `entity` | Entity (light), schaltbar | ja |  |
| `icon` | Text |  | höchstens 48 Zeichen |

#### Karte `media`

Zusätzliche Attribute für den Browser: media_title, media_artist, volume_level, is_volume_muted, app_name.

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `players` | Liste von Objekten | ja | höchstens 8 Einträge |
| `players[].entity` | Entity (media_player), schaltbar | ja |  |
| `players[].name` | Text |  | höchstens 60 Zeichen |
| `players[].icon` | Text |  | höchstens 48 Zeichen |
| `players[].actions` | Liste (Text) |  | höchstens 16 Einträge |
| `players[].attributes` | Liste (Text) |  | höchstens 8 Einträge |

#### Karte `mode-select`

Zusätzliche Attribute für den Browser: options.

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `entity` | Entity (input_select, select), schaltbar: select_option |  |  |
| `options` | Liste von Objekten |  | mindestens 1 Eintrag; höchstens 8 Einträge |
| `options[].value` | Text | ja | 1–64 Zeichen |
| `options[].label` | Text |  | höchstens 40 Zeichen |
| `options[].icon` | Text |  | höchstens 48 Zeichen; Standard: `light_mode` |
| `modes` | Liste von Objekten |  | höchstens 6 Einträge |
| `modes[].id` | Text | ja | Muster `^[a-z][a-z0-9_]{0,47}$` |
| `modes[].label` | Text | ja | höchstens 40 Zeichen |
| `modes[].icon` | Text |  | höchstens 48 Zeichen; Standard: `light_mode` |
| `modes[].entity` | Entity (input_boolean, switch), schaltbar | ja |  |

#### Karte `notices`

Zusätzliche Attribute für den Browser: keine.

Keine eigenen Felder.

#### Karte `people`

Zusätzliche Attribute für den Browser: keine.

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `persons` | Liste von Objekten | ja | höchstens 6 Einträge |
| `persons[].label` | Text | ja | 1–3 Zeichen |
| `persons[].name` | Text |  | höchstens 40 Zeichen |
| `persons[].entity` | Entity (person, device_tracker) | ja |  |

#### Karte `pin`

Zusätzliche Attribute für den Browser: keine.

Keine eigenen Felder.

#### Karte `pipeline`

Zusätzliche Attribute für den Browser: keine.

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `projects` | Liste von Objekten | ja | mindestens 1 Eintrag; höchstens 4 Einträge; nur der Host |
| `projects[].name` | Text | ja | 1–40 Zeichen |
| `projects[].project` | Ganzzahl | ja | 1–… |
| `projects[].view` | Ganzzahl | ja | 1–… |
| `projects[].open` | Ganzzahl | ja | 1–… |
| `projects[].work` | Ganzzahl | ja | 1–… |
| `projects[].review` | Ganzzahl | ja | 1–… |
| `waiting_label` | Text |  | höchstens 48 Zeichen; nur der Host; Standard: `jarvis:wartet` |

#### Karte `quick`

Zusätzliche Attribute für den Browser: keine.

Keine eigenen Felder.

#### Karte `room`

Zusätzliche Attribute für den Browser: brightness, color_temp_kelvin, rgb_color, color_mode, supported_color_modes, current_position, media_title, media_artist, volume_level, is_volume_muted, app_name, current_temperature, temperature, hvac_action, min_temp, max_temp, target_temp_step.

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `id` | Text | ja | höchstens 48 Zeichen |
| `name` | Text | ja | 1–40 Zeichen |
| `icon` | Text |  | höchstens 48 Zeichen; Standard: `meeting_room` |
| `light` | Entity (light, switch), schaltbar |  |  |
| `presence` | Entity (binary_sensor) |  |  |
| `auto_light` | Entity (input_boolean, switch), schaltbar: turn_on, turn_off |  |  |
| `climate` | Entity (climate), schaltbar |  |  |
| `temperature` | Entity (sensor) |  |  |
| `humidity` | Entity (sensor) |  |  |
| `lights` | Liste von Objekten |  | höchstens 12 Einträge |
| `lights[].entity` | Entity (light), schaltbar | ja |  |
| `lights[].name` | Text |  | höchstens 60 Zeichen |
| `lights[].icon` | Text |  | höchstens 48 Zeichen |
| `lights[].actions` | Liste (Text) |  | höchstens 16 Einträge |
| `lights[].attributes` | Liste (Text) |  | höchstens 8 Einträge |
| `switches` | Liste von Objekten |  | höchstens 8 Einträge |
| `switches[].entity` | Entity (switch, input_boolean, fan), schaltbar | ja |  |
| `switches[].name` | Text |  | höchstens 60 Zeichen |
| `switches[].icon` | Text |  | höchstens 48 Zeichen |
| `switches[].actions` | Liste (Text) |  | höchstens 16 Einträge |
| `switches[].attributes` | Liste (Text) |  | höchstens 8 Einträge |
| `scenes` | Liste von Objekten |  | höchstens 8 Einträge |
| `scenes[].entity` | Entity (scene, script), schaltbar | ja |  |
| `scenes[].name` | Text |  | höchstens 60 Zeichen |
| `scenes[].icon` | Text |  | höchstens 48 Zeichen |
| `scenes[].actions` | Liste (Text) |  | höchstens 16 Einträge |
| `scenes[].attributes` | Liste (Text) |  | höchstens 8 Einträge |
| `scenes[].mode` | Text |  | höchstens 48 Zeichen |
| `covers` | Liste von Objekten |  | höchstens 8 Einträge |
| `covers[].entity` | Entity (cover), schaltbar | ja |  |
| `covers[].name` | Text |  | höchstens 60 Zeichen |
| `covers[].icon` | Text |  | höchstens 48 Zeichen |
| `covers[].actions` | Liste (Text) |  | höchstens 16 Einträge |
| `covers[].attributes` | Liste (Text) |  | höchstens 8 Einträge |
| `media` | Entity (media_player), schaltbar |  |  |
| `sensors` | Liste von Objekten |  | höchstens 8 Einträge |
| `sensors[].entity` | Entity (sensor, binary_sensor) | ja |  |
| `sensors[].name` | Text |  | höchstens 60 Zeichen |
| `sensors[].icon` | Text |  | höchstens 48 Zeichen |
| `sensors[].actions` | Liste (Text) |  | höchstens 16 Einträge |
| `sensors[].attributes` | Liste (Text) |  | höchstens 8 Einträge |
| `sensors[].kind` | Text |  | Werte: `temperature`, `humidity`, `window`, `door`, `motion`, `value`; Standard: `value` |

#### Karte `sensor`

Zusätzliche Attribute für den Browser: keine.

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `entity` | Entity (sensor, binary_sensor) | ja |  |
| `icon` | Text |  | höchstens 48 Zeichen |

#### Karte `tasks`

Zusätzliche Attribute für den Browser: keine.

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `lists` | Liste von Objekten | ja | höchstens 4 Einträge |
| `lists[].id` | Text | ja | Muster `^[a-z][a-z0-9_]{0,47}$` |
| `lists[].label` | Text | ja | 1–24 Zeichen |
| `lists[].entity` | Entity (todo) | ja |  |

#### Karte `timer`

Zusätzliche Attribute für den Browser: keine.

Keine eigenen Felder.

#### Karte `vacuum`

Zusätzliche Attribute für den Browser: battery_level, status.

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `vacuums` | Liste von Objekten | ja | höchstens 2 Einträge |
| `vacuums[].entity` | Entity (vacuum), schaltbar | ja |  |
| `vacuums[].name` | Text |  | höchstens 60 Zeichen |
| `vacuums[].icon` | Text |  | höchstens 48 Zeichen |
| `vacuums[].actions` | Liste (Text) |  | höchstens 16 Einträge |
| `vacuums[].attributes` | Liste (Text) |  | höchstens 8 Einträge |

#### Karte `weather`

Zusätzliche Attribute für den Browser: temperature, temperature_unit, humidity.

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `entity` | Entity (weather) | ja |  |

### Features

#### Feature `away`

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `steps` | Liste von Objekten | ja | mindestens 1 Eintrag; höchstens 12 Einträge |
| `steps[].entity` | Entity | ja |  |
| `steps[].action` | Text | ja | 1–64 Zeichen |
| `steps[].name` | Text |  | höchstens 40 Zeichen |
| `check_openings` | Ja/Nein |  | Standard: `true` |

#### Feature `guests`

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `wifi` | Entity (image) |  |  |
| `pairdrop` | Entity (image) |  |  |
| `text` | Text |  | höchstens 400 Zeichen |

#### Feature `night`

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `mode_entity` | Entity (input_boolean, switch, binary_sensor) |  |  |
| `system_modes` | Liste (Text) |  | höchstens 8 Einträge |
| `start` | Text |  | Muster `^([01]\d|2[0-3]):[0-5]\d$` |
| `end` | Text |  | Muster `^([01]\d|2[0-3]):[0-5]\d$` |
| `brightness` | Ganzzahl |  | 0–255; Standard: `2` |
| `wake_seconds` | Ganzzahl |  | 5–600; Standard: `30` |
| `values` | Liste von Objekten |  | höchstens 3 Einträge |
| `values[].entity` | Entity (sensor, weather, alarm_control_panel, binary_sensor) | ja |  |
| `values[].icon` | Text |  | höchstens 48 Zeichen; Standard: `info` |
| `values[].label` | Text |  | höchstens 24 Zeichen |

#### Feature `safety`

| Feld | Typ | Pflicht | Grenzen |
|---|---|---|---|
| `alarm` | Entity (alarm_control_panel) |  |  |
| `smoke` | Liste von Objekten |  | höchstens 16 Einträge |
| `smoke[].entity` | Entity (binary_sensor) | ja |  |
| `smoke[].name` | Text |  | höchstens 40 Zeichen |
| `smoke[].room` | Text |  | höchstens 48 Zeichen |
| `smoke[].problems` | Liste von Entities (binary_sensor) |  | höchstens 6 Einträge |
| `openings` | Liste von Objekten |  | höchstens 24 Einträge |
| `openings[].entity` | Entity (binary_sensor) | ja |  |
| `openings[].name` | Text |  | höchstens 60 Zeichen |
| `openings[].icon` | Text |  | höchstens 48 Zeichen |
| `openings[].actions` | Liste (Text) |  | höchstens 16 Einträge |
| `openings[].attributes` | Liste (Text) |  | höchstens 8 Einträge |

<!-- cards:end -->

**Nur für den Host.** Der Browser bekommt die Konfiguration einer Karte, aber nicht die Felder, mit denen nur der
Host arbeitet: `checks.nodes[].url`, `checks.apps[].url` und `pipeline.projects`. Das gilt für die eingebauten
Karten; die Konfiguration einer Karte aus einem Karten-Paket geht vollständig an den Browser, weil deren Code dort
läuft.

## Rechte: `access.yaml`

Eine Datei je Quelle (oder in der Oberfläche):

```yaml
permissions:
  - { id: dash.technik.view, label: Technik ansehen }
  - { id: dash.technik.control, label: Technik schalten, description: Optional }
roles:
  - id: technik
    label: Technik
    permissions: [dash.technik.view, dash.technik.control]
    auto_map_groups: [INT_ADMIN]
    description: Optional
```

- IDs folgen der Regel des Cores für zur Laufzeit gemeldete Rechte: `[a-z0-9][a-z0-9_.-]{0,63}`, **ohne Doppelpunkt**.
  Im Core heißt das Recht `plugin:lyndrix.plugin.extended_dashboards:dash.technik.view`.
- Eine Rolle darf nur Rechte nennen, die dasselbe Dokument deklariert. IDs sind je Liste eindeutig.
- Grenzen: 200 Rechte, 50 Rollen, 10 `auto_map_groups` je Rolle, `label` 1–100 Zeichen, `description` höchstens 500.
- Rechte, die Dashboards nennen (`access.view`, `access.control` am Dashboard und an Ansichten), aber kein
  `access.yaml` deklariert, sind eine **Warnung**, kein Fehler (`permission_undeclared`).
- Gruppen und Zuweisungen bleiben in der Benutzerverwaltung des Cores.

## Fehler

Prüfungen geben ihre Ergebnisse als Daten zurück, nie als Ausnahme: ein `ValidationResult` mit `ok`, `errors`,
`warnings` und – bei Erfolg – dem Modell. Jeder Fehler:

```json
{"path": "views[0].cards[3].light", "line": 12, "column": 14, "message": "…", "code": "entity"}
```

`line` und `column` zählen ab 1 und zeigen auf den Wert (bei unbekannten Schlüsseln auf den Schlüssel); fehlt der
Text, sind sie `null`. Es werden alle Fehler gesammelt, höchstens 100 – danach folgt ein Eintrag mit dem Code
`too_many_errors`. Codes: `yaml_syntax`, `unsupported`, `duplicate_key`, `too_large`, `empty`, `type`, `required`,
`unknown_key`, `unknown_type`, `unknown_feature`, `enum`, `const`, `range`, `length`, `pattern`, `min_items`, `max_items`,
`one_of`, `entity`, `duplicate`, `reference`, `forbidden`, `too_many_errors`.

Eine **Warnung** (das Dokument bleibt gültig): `card_pack_missing`. Eine Karte, deren Typ ein Karten-Paket mitbrachte,
das gerade nicht verfügbar ist (siehe `card-contract.md`), wird weggelassen; der Rest des Dashboards wird ausgeliefert.
Ein Typ, den es nirgends je gab, bleibt der Fehler `unknown_type`.

### Was das Laden ablehnt

Das YAML wird sicher gelesen: keine Anker, Aliase und Merge-Keys (`<<`), keine Anwendungs-Tags (`!!python/…`,
`!!binary`, …), doppelte Schlüssel sind ein Fehler. Grenzen: 128 KiB je Dokument, 32 Ebenen Tiefe, 50 000 Werte,
10 000 Zeichen je Text. Uhrzeiten wie `22:30` gehören in Anführungszeichen, sonst liest YAML 1.1 sie als Zahl.

## Umstellung vom alten Wand-Format

Das alte Format war die Konfiguration der Wandansicht, die es seit 0.6.0 nicht mehr gibt. Das Plugin liest es nur
noch einmal: Hat eine Installation ein Dokument `wall.legacy.yaml` und noch kein `wall.yaml`, entsteht beim Start
daraus das Dashboard `wall`. Das alte Dokument bleibt gespeichert, bis es jemand in der Verwaltung löscht; es
lässt sich nicht mehr ändern. Ein Beispiel im alten Format liegt als Testvorlage unter
`tests/fixtures/wall.legacy.example.yaml`.

`convert_legacy(yaml_text)` macht aus dem alten Dokument (`version: 1`) **ein** Dashboard `wall` mit
`layout: {type: stage, width: 1280, height: 800}` und `defaults.connector: ha`. Das Ergebnis ist verlustfrei:
`to_legacy` rechnet es zurück, und der Umsetzer prüft das selbst und meldet Abweichungen im Bericht.

| Altes Format | Neues Format |
|---|---|
| `title` | `title` des Dashboards |
| `header.weather` | Kopfkarte `weather` |
| `header.system_mode`, `header.modes` | Kopfkarte `mode-select` (`entity`, `options`, `modes`) |
| `header.persons` | Kopfkarte `people` |
| `header.alarm` | Feature `safety`, Feld `alarm` |
| immer sichtbar: Uhr, Hinweise | Kopfkarten `clock`, `notices` |
| immer sichtbar: Jarvis, Timer | Seitenkarten `jarvis`, `timer` |
| `house.lights`, `house.light_groups` | Karte `all-lights` (`entity`, `light_groups`), `id: all_lights` |
| `house.covers` | Karte `covers`, `id: covers` |
| `rooms[]` | Karten `room`, Felder unverändert, `id` = Raum-ID |
| `tiles` | Reihenfolge der Karten in `cards`; `quick` wird die Karte `quick` (`id: quick`) |
| Räume ohne Eintrag in `tiles` | `room`-Karten mit `hidden: true` |
| `strip.energy`, `strip.devices`, `strip.vacuums` | Karten `energy`, `devices` (`devices`), `vacuum` (`vacuums`) in `cards` |
| `strip.calendar` | Seitenkarte `calendar` |
| `tasks.lists` | Seitenkarte `tasks` (`lists`) |
| `media.players` | versteckte Karte `media` (`players`); `quick` bietet sie an |
| `night`, `safety`, `away`, `guests` | gleichnamige `features` |
| `admin.nodes`, `admin.apps` | Karte `checks` in der Ansicht `admin` |
| `admin.groups[]` | je Gruppe eine Karte `entities` in `admin` (`title`, `icon`, `values` → `entities`) |
| `admin.jarvis` | Karte `pipeline` in `admin` |

Die Karten-IDs `all_lights`, `covers`, `quick` und die Raum-IDs sind dieselben wie im alten Format. Eine eigene
Kachelreihenfolge je Tablet gibt es nicht mehr; dafür dient eine eigene Ansicht oder ein eigenes Dashboard.

**Admin-Bereich.** Das alte Plugin schränkte ihn nicht ein: jeder Benutzer mit Leserecht sah ihn. Die Ansicht
`admin` hat deshalb zunächst **kein** `access`. Wer ihn schützen will, trägt `access: { view: dash.wall.admin }` an
der Ansicht ein (der Umsetzer kann das mit `admin_permission=` gleich tun) und deklariert das Recht in
`access.yaml`.

**Was dabei nicht mitgeht:** Kommentare der Datei (sie sind keine Daten; die Ausgabe trägt einen Hinweis im Kopf),
und die Reihenfolge der Räume *außerhalb* der Kachelreihenfolge – das neue Format kennt eine Kartenreihenfolge, die
Räume folgen ihr. Das ändert nur die Reihenfolge im Szenen-Popup. Felder ohne Platz im neuen Format gibt es nicht.

**Verglichen** wird das vollständige validierte alte Modell (`model_dump`), nicht die Client-Sicht: die Client-Sicht
lässt Prüf-URLs, Vikunja-IDs und das Warte-Label des Admin-Bereichs weg und wäre kein Beweis. Normalisiert wird nur,
was das neue Format ausdrücklich macht: die wirksame Kachelreihenfolge statt „leer heißt Standard“ und Räume nach ID.

## Karten-Pakete: das Schema

`app/cards.json` und die Dateien der Karten-Pakete haben dieselbe Form:

```json
{
  "cards": {"<typ>": {"title": "…", "description": "…", "schema": {…}, "attributes": ["…"]}},
  "features": {"<name>": {"title": "…", "description": "…", "schema": {…}}}
}
```

Erlaubt ist nur diese Teilmenge von JSON Schema 2020-12; alles andere lehnt das Laden ab:

`type`, `properties`, `required`, `additionalProperties` (nur `false`), `items`, `enum`, `const`, `default`,
`minimum`, `maximum`, `minLength`, `maxLength`, `minItems`, `maxItems`, `pattern`, `oneOf`, `$defs` / `$ref` (nur
`#/$defs/<name>` im selben Dokument), `title`, `description`

und die Erweiterungen `x-entity` und `x-server-only` (siehe unten). Dazu zwei Regeln: Objektschemas schließen sich selbst (`additionalProperties: false`), und
jedes Schema nennt seinen `type` (außer `$ref` und `oneOf`). `default` muss zum eigenen Schema passen.

`"x-entity"` steht an einem Textfeld oder an einer Liste von Texten und hat die Form `true` oder
`{"domains": ["light", "switch"], "control": true | ["turn_on", "turn_off"]}`. `domains` schränkt die erlaubten
Domains ein. `control` fehlt standardmäßig: das Feld wird nur angezeigt. `control: true` erlaubt, die Entity zu
schalten (alles, was der Konnektor für ihre Domain deklariert); eine Liste (1 bis 32 Namen, `^[a-z][a-z0-9_]{0,47}$`)
erlaubt höchstens diese Aktionen.

**Geschwister-Konvention.** Steht neben einem Entity-Feld im selben Objekt eine Liste `actions` (Texte), engt sie die
Aktionen dieser Referenz ein, nie weiter: das Ergebnis ist der Schnitt mit dem `control` des Schemas. Eine Liste
`attributes` im selben Objekt nennt zusätzliche Attribute, die der Browser für diese Entity bekommt (verbotene wie
`token` lehnt die Validierung ab). Beide müssen, wenn ein Schema sie neben einem Entity-Feld deklariert, Listen von
Texten sein; das Laden prüft das.

`"x-server-only": true` steht an einer Eigenschaft (oder an einer Definition, auf die sie verweist), in beliebiger
Tiefe. Der Wert wird wie jeder andere validiert, aber aus dem Dokument für den Browser (`client_document`)
entfernt. Zusammen mit `x-entity` am selben Feld ist es ein Fehler: ein Entity-Feld muss der Host prüfen und
anzeigen können.

`minItems` verlangt eine Mindestzahl von Einträgen (Fehlercode `min_items`).

### Was der Server durchsetzt

Das Modell trägt die Regeln; der Host wendet sie an, der Browser entscheidet nichts.

- `DashboardModel.entity_rules()` liefert je qualifizierter Entity, die irgendwo schaltbar ist, eine `EntityRule`:
  `actions` (Schnitt aller schaltbaren Vorkommen; `None` = alles, was der Konnektor für die Domain deklariert),
  `readonly` und `confirm` (wahr, wenn ein schaltbares Vorkommen in einer entsprechend wirksamen Karte steht),
  `views` (Ansichten mit einem schaltbaren Vorkommen; der Host verlangt das Recht auf mindestens eine davon) und
  `cards` (`<Ansicht>/<Karte>`). Eine Entity, die nur angezeigt wird, hat keine Regel und ist nie schaltbar. Features
  sind nie schaltbar.
- `entity_attributes(view_ids=None)` liefert je Entity die zusätzlichen Attribute: die `attributes` der Kartentypen
  plus die Geschwister-`attributes`, ohne verbotene Namen, begrenzt auf die Ansichten und die Features.
- `client_document()` enthält keine `x-server-only`-Felder (bei den eingebauten Karten: die URLs von `checks`,
  `pipeline.projects` und `pipeline.waiting_label`).

## Für Entwickler

Alles liegt in `app/model/`; nichts davon hängt an Service, Router oder Oberfläche.

| Aufgabe | Aufruf |
|---|---|
| Dashboard prüfen | `validate_dashboard_text(text, registry=None) -> ValidationResult[DashboardModel]` (`dashboard.py`) |
| Geparste Daten prüfen | `validate_dashboard_data(data, registry=None, positions=None)` |
| `access.yaml` prüfen | `validate_access_text(text) -> ValidationResult[AccessModel]` (`access_doc.py`) |
| Nicht deklarierte Rechte | `undeclared_permissions(dashboards, declared_ids) -> list[Issue]` |
| Karten laden | `CardRegistry.builtin()`, `CardRegistry.from_file(path)`, `.merged_with(paket)` (`card_schema.py`) |
| Einzelne Konfiguration | `validate_against_schema`, `collect_entity_refs`, `qualify_entities`, `apply_defaults` |
| Altes Format umwandeln | `convert_legacy(text, registry=None, *, admin_permission=None) -> (text, bericht)` (`legacy_convert.py`) |
| Zurückrechnen | `to_legacy(model) -> dict`, `legacy_differences(altes_modell, dict) -> list[str]` |

Das Modell (`DashboardModel`) liefert unter anderem `cards`, `views[].region(name)`, `allowed_entities(view_ids=None)`,
`feature_entities()`, `connectors_used`, `card_types_used`, `permissions_referenced` (mit Position),
`client_document(view_ids=None)` und `client_etag()`.

Die Feldtabellen oben aktualisiert `python3 scripts/card_reference.py`; ein Test schlägt fehl, wenn sie von
`app/cards.json` abweichen.
