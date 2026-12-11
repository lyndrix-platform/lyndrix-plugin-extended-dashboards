# Changelog

Alle nennenswerten Änderungen an diesem Plugin. Das Format folgt
[Keep a Changelog](https://keepachangelog.com/de/1.1.0/); die Version entspricht der `version` im Manifest.

## [Unreleased]

## [0.7.1] - 2026-12-11

### Behoben
- **CodeQL `py/stack-trace-exposure`:** Die Fehlerantworten der Quellen-, Dokument- und Zugriffs-Routen setzten ihr
  `message` aus `str(exc)` zusammen. Jetzt tragen `SourceError`, `NotFound`, `Invalid` und `SourceConfigError` ihren für
  den Aufrufer verfassten Text als eigenes Feld `message`; die Routen zeigen nur dieses Feld, nie die Darstellung der
  Ausnahme oder ihrer Ursache.
- Fehlschlag beim Abruf einer Git-Quelle (`POST /sources/{name}/sync`): `message` ist jetzt für alle gleich („the remote
  reported an error (details are shown to administrators)“); der Rohtext des Git-Bausteins steht nur für Superadmins im
  Feld `detail` (vorher in `message`, mit Präfix `git:`). Status und Code (`502 sync_failed`) bleiben. Der gespeicherte
  `last_error` einer Quelle ist unverändert.

## [0.7.0] - 2026-12-11

### Hinzugefügt
- **Karte `pin`:** gibt den Sprachassistenten eines Tablets per PIN für wenige Minuten frei (Plugin
  `lyndrix.plugin.pin_approval`, Ziffernfeld `PinDialog` der Shell ab 1.11.0). Sie zeigt Gesperrt, die Restzeit,
  den Sperr-Countdown nach Fehleingaben (bei einer Gesamtsperre ohne Countdown: „bis ein Admin entsperrt“) und sagt,
  wenn etwas fehlt (nicht eingerichtet, abgeschaltet, Shell zu alt, Sprachinstanz unterstützt es noch nicht).
- **Brücke zum Jarvis-Socket:** `elevate`, `lock`, `talk`, Anzeige des erkannten Satzes mit Senden und Verwerfen,
  Rückfragen laufender Aufträge mit Erlauben und Ablehnen, die Antwort an den angezeigten Text gebunden (`qid`).
  Gesendet wird nur auf Tipp; PIN und Ticket werden weder
  gespeichert noch protokolliert. Ein Wechsel der Ansicht beendet die Freigabe; ein Widerruf beim PIN-Plugin erreicht
  eine laufende Sprachinstanz nicht. Einzelheiten und Grenzen im README, „PIN-Freigabe“.
- **Entwicklung:** Karten-Tests mit DOM (`jsdom`, neue Entwicklungsabhängigkeit).

### Geändert
- Die Nachtansicht zeigt den Jarvis-Zustand auch, wenn das Dashboard nur die Karte `pin` hat, und setzt aus,
  solange eine Freigabe läuft.

## [0.6.1] - 2026-12-11

### Geändert

- Rauchmelder: Lässt sich ein Zusatzsensor eines Melders (Batterie, Störung, Verbindung …) nicht lesen, also nicht
  erreichbar, „unknown“ oder nicht vorhanden, steht in seiner Zeile der Hausübersicht „Status teils unbekannt“ mit
  Fragezeichen statt „alles in Ordnung“ mit Haken. Rauch, ein nicht erreichbarer Melder und gemeldete Probleme gehen
  vor. Warnstufe und Abzeichen ändern sich dadurch nicht.

## [0.6.0] - 2026-12-09

Die Wandansicht des früheren Wall Dashboard ist entfernt. Ihr Funktionsumfang ist seit 0.4.0 ein Dashboard im
Bühnen-Layout; das Plugin zeigt jetzt nur noch Dashboards aus Dokumenten und hält selbst keine Verbindung zu Home
Assistant mehr. Was ein Betreiber tun muss, steht im README unter „Umstieg auf 0.6.0“.

### Entfernt
- **Oberfläche:** die alte Wandansicht samt Einrichtungsseite, ihr Eintrag in der Übersicht und die Adresse
  `?legacy=1` (der Parameter wird ignoriert).
- **Routen:** `GET /config`, `GET /config/raw`, `POST /config/validate`, `PUT /config`, `GET /state`,
  `POST /stream/ticket`, `GET /stream`, `POST /action`, `GET /tasks`, `GET /calendar`, `POST /away`,
  `GET /image/{entity_id}`, `GET /admin/status`, `GET /admin/pipeline`, `GET /tablets`, `PUT /tablets/{client_id}`,
  `DELETE /tablets/{client_id}`. Ersatz sind die Routen unter `/dashboards/{id}/…` und `/documents/…`
  (Tabelle im README); für `/tablets` gibt es keinen.
- **Einstellungen:** `ha_url`, `ha_token`, `ha_verify_tls`, `demo_mode`. Der Zugang zu Home Assistant gehört zum
  Konnektor (Reiter „Zugänge“), zum Ansehen ohne angebundenes System dient `demo_connector`.
- **`GET /status`:** die Felder `configured`, `config_etag`, `config_errors`, `ha`, `streams`, `entities_cached`,
  `entities_configured` und unter `settings` die Angaben zu Home Assistant und zum Demo-Modus.
- **Bus:** das Ereignis `extended_dashboards:config_changed`.
- **Beispiel:** `examples/dashboard.example.yaml` (altes Format); es liegt als Testvorlage unter
  `tests/fixtures/wall.legacy.example.yaml`. Vorlage für eine Wand ist `examples/dashboard.wall.yaml`.

### Geändert
- Die Tablet-Adresse `…/dashboards?kiosk=1&client=<kennung>` bleibt gültig und zeigt jetzt das einzige Dashboard,
  das das Konto sieht, im Kiosk-Modus der Bühne; `client` bleibt dabei erhalten (Jarvis hängt daran). Sieht das
  Konto mehrere Dashboards, erscheint die Übersicht, und eine Auswahl dort bleibt im Kiosk-Modus.
- Im Kiosk-Modus wird die Liste der Dashboards nach einem Fehler von selbst erneut geladen (ein Tablet, das vor
  dem Server startet, erholt sich ohne Berührung).
- Ein Dokument der Art `legacy` (`wall.legacy.yaml`) wird nicht mehr gelesen, ausgeliefert oder geschrieben. Die
  Verwaltung zeigt es als „wird nicht mehr unterstützt“; es lässt sich dort ansehen und löschen
  (`DELETE /documents/local/wall.legacy.yaml`). Speichern und Wiederherstellen einer Revision lehnt der Server ab
  (`400 invalid_path`). **Gelöscht wird es nie von selbst.**
- Die einmalige Umwandlung bleibt: Eine Installation, die nur das alte Dokument hat, bekommt daraus beim Start das
  Dashboard `wall` (`wall.yaml`). Das Dashboard `wall` folgt Änderungen am alten Dokument nicht mehr.
- Der Raum eines Timers oder Hinweises (`room`) ist die `id` einer Karte `room` eines Dashboards.
- Die Daten der Karten `checks` und `pipeline` kennen keinen Demo-Modus mehr; ohne `vikunja_url`/`vikunja_token`
  meldet `pipeline` „nicht eingerichtet“.
- `health()` meldet nur noch die Dashboards: ohne Dashboard `ok` mit `reason: no_dashboard`, `degraded` nur bei
  einem Zugang, der scheitert.
- Die Kategorie der Einstellungen `vikunja_url`/`vikunja_token` heißt „Pipeline“ statt „Admin“.
- `ui_bundle.js` ist rund 30 kB gzip kleiner (rund 77 statt 106 kB); das Budget sinkt von 120 auf 95 kB gzip.
- Die lokale Vorschau (`dev/serve.py`) zeigt nur noch die Dashboards; `--empty` startet ohne Dokumente.
- README neu geordnet (Einrichtung, Konfiguration und Bedienung beschreiben die Dashboards und verweisen auf
  `docs/`), `docs/api.md` beschreibt jetzt auch Timer, Hinweise, Jarvis und `GET /status` vollständig.

### Was liegen bleibt
- Das Dokument `wall.legacy.yaml`, bis es jemand löscht.
- Die Tabelle `extended_dashboards_tablets` mit ihren Zeilen. Keine Route schreibt sie mehr; ein Timer liest noch
  den Namen eines dort eingetragenen Tablets. Ein Tablet, das dort nicht steht, startet Timer ohne Zuordnung.
- Die in Vault bzw. den Plugin-Einstellungen gespeicherten Werte von `ha_url`, `ha_token`, `ha_verify_tls` und
  `demo_mode`. Sie werden ignoriert und nicht gelöscht.
- Die Markierungen in `extended_dashboards_meta` (auch `wall_derived_from_legacy`, das nicht mehr gelesen wird).

## [0.5.0] - 2026-12-09

Die Verwaltung bekommt die Seite für die Zugänge der Konnektoren. Bisher ließ sich ein Zugang (Adresse und Token
z. B. für Home Assistant) nur über die API des Konnektors anlegen.

### Hinzugefügt
- Reiter „Zugänge" in der Verwaltung (`?manage=1&tab=accounts`): je Konnektor die gemeinsamen Zugänge mit Name, ID,
  Standard, Gruppen, Adresse und „Token hinterlegt"; anlegen, ändern, „Verbindung prüfen", löschen (mit Rückfrage).
  Das Formular entsteht aus dem `account_schema` des Konnektors, die Feldtexte kommen aus dessen Sprachdateien.
  Konnektoren ohne `account_schema` stehen als „Braucht keinen Zugang" in der Liste.
- Geheimnis-Felder sind Passwortfelder, die nie vorbelegt werden. Beim Ändern bleibt ein leeres Feld unverändert
  (es wird nicht gesendet); nach dem Speichern steht kein Geheimnis mehr im Formular.
- Fehler des Konnektors stehen am betroffenen Feld. Ohne das Recht `accounts.manage` des Konnektors ist die Liste
  nur lesbar, und die Seite nennt das fehlende Recht.
- `GET /connectors` nennt je Konnektor mit `account_schema` unter `accounts_api`, wo seine Zugänge verwaltet werden
  (`plugin`, `base`, `permission`) und ob der Aufrufer das darf (`manage`). Der Host leitet das Plugin aus dem
  Konnektor-Namen ab (`lyndrix.connector.<name>`) und nennt es nur, wenn ein aktives Plugin dieser ID von der Art
  `connector` geladen ist; sonst steht dort `null`. Bestehende Konnektoren brauchen dafür keine neue Version.
- Auf einem Dashboard, dessen Konnektor noch keinen Zugang hat, sehen Verwalter einen Hinweis mit Link zum Reiter.

### Geändert
- `docs/connector-contract.md` beschreibt jetzt die HTTP-Routen `/accounts`, die die Verwaltung von einem Konnektor
  mit `account_schema` erwartet. Die Bus-Nachrichten sind unverändert.

## [0.4.0] - 2026-12-09

Die neue Dashboard-Oberfläche: Die Seite des Plugins zeigt jetzt die Dashboards aus den Dokumenten statt der
bisherigen Wandansicht. Die bisherige Wand bleibt als eigener Eintrag der Übersicht erreichbar, solange sie
eingerichtet ist.

### Hinzugefügt
- Übersicht aller Dashboards, die der Benutzer öffnen darf, und die Dashboard-Seite selbst: Raster-Ansicht für die
  Shell und Bühne für Wand-Tablets (`?kiosk=1`), Ansichten als Reiter mit eigener Adresse, Vollbild.
- Alle 22 eingebauten Karten (`app/cards.json`) sowie die Features `safety` (Rauchmelder, Fenster und Türen) und
  `night` (Nachtansicht). Die Schemas der Karten kommen zur Laufzeit aus `GET /cards`.
- Verwaltung unter `?manage=1` (Recht `dashboards.manage`): Dokumente mit YAML-Editor, Prüfung beim Tippen,
  Revisionen und Konflikt-Auflösung; Quellen (`db`, `git`, `path`); Rechte (`access.yaml`). Sie wird als zweite
  Datei `ui_manage.js` erst bei Bedarf nachgeladen.
- „Alle weg" fragt den Server nach offenen Fenstern und Türen und nennt offene und solche mit unbekanntem Zustand
  getrennt, bevor die Schritte laufen.
- Zeile der Karte `entities`: die Klasse `healthy` für `device_class` (an = „in Ordnung", aus = „Problem").
- Karten aus Karten-Paketen: Die Dashboard-Seite lädt das Bundle eines Pakets, sobald das gezeigte Dashboard eine
  seiner Karten enthält, und übernimmt daraus nur die Typen, die der Server dem Paket zuordnet. Bis das Bundle da
  ist, zeigt die Zelle einen Platzhalter (lädt, fehlgeschlagen, Typ fehlt im Paket). Die Verwaltung listet die
  Pakete mit Zustand und Problemen unter dem Reiter „Quellen". Regeln: `docs/card-contract.md`, „Das Bundle".

### Geändert
- Schalten braucht keinen offenen Stream mehr. Ein zweiter Tipp auf dasselbe Gerät geht nicht verloren (die letzte
  Absicht wird nachgeschickt); Stopp, Pause und Aus gehen sofort raus.
- Ein Wand-Tablet erholt sich von selbst: Dokument und Stream werden mit gestreuten, wachsenden Abständen erneut
  versucht. Bei unterbrochener Verbindung bleiben die letzten Werte bis zu fünf Minuten abgedunkelt stehen.
- Die Oberfläche wird in zwei Dateien gebaut (`npm run build`): `ui_bundle.js` (Budget 120 kB gzip) und
  `ui_manage.js` (Budget 40 kB gzip).
- Adressen: Ein Dashboard hat die Adresse `?dashboard=<id>` (für Wand-Tablets mit `&kiosk=1`). Die bisherige
  Tablet-Adresse `?kiosk=1` ohne Dashboard zeigt weiter die bisherige Wand, solange diese eingerichtet ist; ein
  Upgrade ändert also nicht, was ein Tablet an der Wand zeigt. Ohne eingerichtete Wand öffnet sie die Übersicht
  bzw. das einzige sichtbare Dashboard.
- `window.__lyndrix_dashboard.registerCard` ersetzt keinen vergebenen Namen mehr (registriert, eingebaut oder
  einem Karten-Paket zugeordnet); der Aufruf wird mit einer Warnung abgelehnt.
- Kein fester Eintrag des Plugins in der Seitenleiste mehr, Einträge nur je Dashboard (wie in 0.3.1, siehe dort).

### Noch nicht enthalten
- Die Verwaltung hat noch keine Seiten für die Zugänge der Konnektoren und für die Ziele der Online-Prüfung.

## [0.3.1] - 2026-12-09

Als eigene Version auf dem Stand von 0.3.0 veröffentlicht (Zweig `release/0.3`); die Änderung ist auch in `main`
enthalten.

### Geändert
- Das Plugin hat keinen festen Eintrag in der Seitenleiste mehr. Bisher stand dort „Extended Dashboards" neben dem
  Eintrag des Dashboards und zeigte dieselbe Seite. Jetzt gibt es je Dashboard mit `nav: true` einen Eintrag; nur
  solange kein Dashboard einen hat, führt ein Eintrag „Dashboards" zur Seite des Plugins. Deren Adresse bleibt.
  Auch die Kachel des Plugins auf dem eingebauten Dashboard der Shell entfällt (sie hängt am selben Merkmal).

## [0.3.0] - 2026-12-07

Karten-Pakete: eigene Plugins können Kartentypen mitbringen. Für bestehende Dashboards ändert sich nichts.

### Hinzugefügt
- Karten-Pakete (H8, `docs/card-contract.md`): Plugins der Art `card` (`lyndrix.card.<name>`) melden ihre Kartentypen
  über den Bus an (`dash:cards_discover`, `dash:cards`, `dash:cards_bye`, nur lokal). Der Host nimmt eine Meldung nur
  von einem aktiven Karten-Plugin an (`core.api.module_registry`; ohne sie wird alles abgelehnt), prüft jedes Schema
  wie seine eigene `app/cards.json`, nimmt Meldungen ganz oder gar nicht an und lässt den Ersten einen Typnamen
  behalten. Das Karten-Register ist deterministisch (eingebaut + Pakete nach Plugin-ID und Typ).
- Fällt ein Paket weg, bleiben seine Typen 60 Sekunden (Neuladen/Upgrade); danach lassen Dashboards die Karte weg
  und melden die Warnung `card_pack_missing` – das Dashboard bleibt gültig. Ein Typ, den es nie gab, bleibt
  `unknown_type`.
- Die Typnamen, die Karten-Pakete je brachten, werden in der gemeinsamen Datenbank gemerkt
  (`extended_dashboards_meta`, Schlüssel `card_pack_types`; nur Namen, keine Schemas). Nach einem Neustart wird aus
  `unknown_type` sofort `card_pack_missing` (Karte weggelassen, Dashboard ausgeliefert), bis das Paket sich meldet.
  `GET /cards` → `packs` zeigt solche Pakete als `state: "missing"`, `/status` zählt sie (`missing`).
- `GET /cards`: je Typ `plugin` und `control`, dazu `packs`; `GET /status`: `dashboards_host.card_packs`.
- `app/testing/card_pack.py`: `check_cards_file` und `CardPackHarness` für die Tests eines Pakets.

### Behoben
- Der Katalog schlüsselt seinen Prüf-Cache nach einer Register-Nummer statt nach `id()`; nach mehreren schnellen
  Wechseln des Karten-Registers konnte eine freigegebene Adresse einen veralteten Prüfbefund liefern.

## [0.2.0] - 2026-12-07

Erste veröffentlichte Version. Sie bringt den Unterbau für Dashboards aus mehreren Datenquellen; als Oberfläche
zeigt sie weiterhin die Wandansicht des Wall Dashboard 0.4.0. Die neue Dashboard-Oberfläche und der Editor folgen
in einer späteren Version. Braucht Lyndrix-Core ab 1.13.0.

### Hinzugefügt
- Fensterprüfung im Host vor der Abwesenheitsfolge (H2e, `docs/api.md` „Weg-Modus“): `POST /dashboards/{id}/away`
  fragt die Kontakte aus `features.safety.openings` beim Konnektor ab (wenn `features.away.check_openings` nicht
  `false` ist) und antwortet bei offenen oder unbekannten ohne `{"confirmed": true}` mit
  `409 confirmation_required` und `error.openings`, ohne etwas auszuführen; die Erfolgsantwort nennt `openings`.
  Bisher prüfte nur der Browser, und der wertete einen unbekannten Zustand als „geschlossen“.
- Konnektor-Vertrag: Abfrage `states` (`{entity_ids: [1–50]}` → `{states: {<entity_id>: {s, lc?}}}`), Teil der
  Fähigkeit `state`, nur vom Host gesendet und über `POST …/query` nicht erreichbar. Demo-Konnektor und
  Prüf-Suite kennen sie (`docs/connector-contract.md`).
- Karte `entities`: Feld `entities[].device_class` (nur Anzeige) – ersetzt die Geräteklasse der Entity, etwa
  `problem` oder `connectivity` für einen Binärsensor ohne Klasse.
- Dokument-API für den Editor (`docs/quellen.md`): `writable` bleibt `null`, solange der Schreibzugriff nie geprüft
  wurde; `rejected_content` / `rejected_hash` liefern den Text einer nie gültigen `git`-/`path`-Datei (nur bei
  passendem Hash); `error.current` bei jedem Konflikt geprüft; `level` auf jeder Meldung und Warnungen
  (`permission_undeclared`) bei `POST /documents/validate` und als `warnings` nach dem Speichern.
- Sperre über alle Core-Instanzen für die Arbeit an einer Quelle (`edash_src:<name>` in der gemeinsamen
  Datenbank). Der Git-Checkout liegt im gemeinsamen Speicher; zwei Instanzen, die gleichzeitig abriefen oder
  speicherten, scheiterten an `index.lock` oder schoben aneinander vorbei. Hält die andere Instanz die Quelle
  länger als 30 Sekunden, antwortet die Route mit `503 source_busy`.
- Laufzeitdaten auf der neuen API (H2c): Stream-Ereignisse `timers` und `notices` für Ansichten mit einer Karte
  `timer` bzw. `notices` (Körper wie `GET /timers` / `GET /notices`, nach dem `snapshot` und bei jeder Änderung);
  `GET /dashboards/{id}/cards/{card_id}/data?view=` liefert die Daten der Karten `checks` und `pipeline`
  (Adressen und Projekt-IDs bleiben im Host, ein einheitliches `404 card_not_found`, Zwischenspeicher je Revision,
  eigene Ratenbegrenzung). Die Berechnung liegt jetzt in `app/logic/card_data.py` und dient auch den alten Routen.
- Timer: `room` darf auch die ID einer `room`-Karte in einem beliebigen Dashboard des Katalogs sein.
- Dashboard-Host (`docs/api.md`): Routen `GET /dashboards`, `GET /dashboards/{id}` (ETag, 304),
  `POST /dashboards/{id}/stream/ticket` und `GET /dashboards/{id}/stream` (Server-Sent Events je Ansicht mit
  `snapshot`, `state`, `status`, `reload`; Ticket an Benutzer, Dashboard, Ansicht und Rechte gebunden; Neuprüfung
  jede Minute und sofort bei Änderungen), `POST …/action`, `POST …/query`, `POST …/away`, `GET /connectors`,
  `GET /cards`, `GET`/`PUT /access`; `/status` meldet `dashboards_host`. Ein Konnektor-Host je Prozess, Anmeldung
  von Rechten und Rollen beim Core nach jeder Änderung, Seitenleisten-Einträge für Dashboards ohne `access.view`.
- Einstellungen `demo_connector`, `max_streams_per_user`, `max_streams_total`, `actions_per_minute`.
- Quellen `git` und `path`: `allow_group_mapping` (Standard aus), damit `auto_map_groups` wirkt.
- Quellen `db`, `git` und `path` (`docs/quellen.md`): Einlesen, Prüfen und Ablegen als Revision, Versionsverlauf
  der `db`-Quelle, Abruf von Git über die Git-Komponente des Cores (Zugangsdaten nur in Vault), erlaubte
  Wurzelordner für `path`, Katalog aller Dokumente (`app/logic/catalog.py`), Schreiben mit optimistischer
  Sperre, Wand-Dashboard als `local/wall.yaml`; Routen `/sources…` und `/documents…`; Ereignis
  `extended_dashboards:documents_changed`; `/status` meldet `problems` und `catalog_version`.
- Serverseitige Regeln aus dem Schema: `x-entity` mit `control` (nur anzeigen ist der Standard), Geschwister-
  `actions` / `attributes`, `DashboardModel.entity_rules()` und `entity_attributes()`; `x-server-only` ersetzt die
  feste Liste der nur dem Host sichtbaren Felder; `minItems` im Schema-Dialekt (stellt die Mindestlängen von
  `mode-select.options`, `away.steps`, `pipeline.projects` wieder her).
- Dashboard-Format als reine Bibliothek unter `app/model/` (noch nicht im Service, Router oder in der Oberfläche
  verdrahtet): YAML mit Positionen, Kartenschemas (`app/cards.json`: 22 Karten, 4 Features), Prüfung eines
  Dashboards und von `access.yaml`, verlustfreier Umsetzer vom alten Wand-Format (`convert_legacy`, `to_legacy`).
  Beschreibung: `docs/dashboard-format.md`; Beispiele `examples/dashboard.wall.yaml`, `examples/access.example.yaml`.

### Geändert
- Konnektor-Vertrag (H2d): Ein Aufruf oder eine Abfrage ist selbst Bedarf. `POST …/action`, `…/query` und
  `…/away` brauchen keinen offenen Stream mehr auf derselben Instanz; hinter einem Lastverteiler ohne
  Sitzungsbindung scheiterte vorher etwa jede zweite Aktion. Der Host sendet unabhängig vom Verbindungszustand
  und wartet 10 s bei verbundenem, sonst 25 s; ein frisch gemeldetes `auth_failed` (jünger als 60 s) lehnt er ohne
  Anfrage ab. Ein vom Konnektor gemeldetes `not_connected` kommt als `503 not_connected` an, nicht mehr als
  `502 rejected`. Der Demo-Konnektor verbindet für einen Aufruf, prüft vorher Zugang, Besitzer, Entity-ID,
  Aktion und Parameter, sendet ohne `dash:want` keinen Zustand und trennt 60 s nach leerer Menge und letztem
  Aufruf; die Ablehnung `unknown_entity` („nicht angefordert“) entfällt, eine ungültige Entity-ID heißt
  `bad_entity`. Die Prüf-Suite prüft das (`linger`, `connection_cap`).
- `health()`: Ohne Konfiguration oder ohne Home Assistant ist der Zustand `ok` mit `note: not_configured` statt
  `degraded`; der Zustand der Konnektoren steht unter `details.dashboards`.

### Behoben
- Ein während des Sendens abgebrochener Aufruf (etwa ein zu großer Körper) hinterließ gelegentlich einen
  Traceback im Log; er endet jetzt als gewöhnliche Ablehnung.
- Demo-Konnektor antwortete nach Deaktivieren und Aktivieren des Plugins nicht mehr (Aufrufe liefen in `504 timeout`):
  Der Host baut ihn nach einem Neustart des Plugins neu auf.
- Eine `access.yaml` mit falschem Typ (z. B. `permissions: 5`) führte beim Prüfen zu einem Absturz statt zu einer
  Fehlermeldung.

## [0.1.0] - 2026-12-06 (nicht veröffentlicht)

Neues Plugin `lyndrix.plugin.extended_dashboards`; setzt das Wall Dashboard 0.4.0 fort (dessen Verlauf steht im
Repository `lyndrix-plugin-wall-dashboard`).

### Geändert
- Neue Identität: Plugin-ID, Name „Extended Dashboards“, Seite `/dashboards`, Bus-Ereignisse
  `extended_dashboards:*`, Sprachdateien `extended_dashboards.{en,de}.json`, Datenbanktabellen
  `extended_dashboards_*`. Funktionsumfang unverändert.
- Die Konfiguration liegt als Dokument (`wall.legacy.yaml`, Art `legacy`) der eingebauten Quelle `local`; der ETag
  ist der Inhalts-Hash.

### Hinzugefügt
- Speichermodell für die nächsten Schritte: Tabellen `_sources`, `_documents` (Revision, letzte gültige Fassung,
  Fehlerstand), `_meta`; Tablets mit `dashboard` und `view` (noch ungenutzt).
- Einmalige Übernahme der Daten des Wall Dashboards (Konfiguration, Tablets, laufende Timer, aktuelle Hinweise)
  mit Markierung `migrated_from_wall_dashboard`, sichtbar in `GET /status`. Einstellungen und Tokens werden nicht
  übernommen.
- Manifest: `kind="app"`, `tags` (optionale Felder, ältere Cores ignorieren sie).
