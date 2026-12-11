# Lyndrix Extended Dashboards

Dashboards aus YAML mit Berechtigungen je Dashboard, Daten aus Connector-Plugins und Karten aus Karten-Plugins:
vom Raster aus Karten in der Shell bis zur Bühne für Wand-Tablets (eine Startseite ohne Scrollen, Räume als
Popup, ein Nachtmodus). Der Browser spricht ausschließlich mit Lyndrix. Die Zugänge zu den angebundenen Systemen
(z. B. Home Assistant) halten die Konnektor-Plugins, und geschaltet wird nur, was in einem Dashboard steht.

| | |
|---|---|
| Plugin-ID | `lyndrix.plugin.extended_dashboards` |
| Version | 0.7.1 (siehe [Stand und Grenzen](#stand-und-grenzen)) |
| Seite | `/apps/lyndrix-plugin-extended_dashboards/dashboards` |
| API | `/api/plugins/lyndrix.plugin.extended_dashboards/…` |
| Core | ab 1.13.0, Platzierung `any` |

Ausführlich in `docs/`: [Dashboard-Format](docs/dashboard-format.md), [API](docs/api.md),
[Rechte je Dashboard](docs/rechte.md), [Quellen](docs/quellen.md),
[Konnektoren schreiben](docs/connector-contract.md), [Karten-Pakete schreiben](docs/card-contract.md).

## Stand und Grenzen

Version 0.2.0 war die erste veröffentlichte Version; 0.3.0 ergänzt Karten-Pakete, 0.4.0 die Dashboard-Oberfläche,
0.5.0 die Seite für die Zugänge der Konnektoren. **0.6.0 entfernt die Wandansicht des früheren Wall Dashboard**
(Oberfläche, Routen, Einstellungen); ihr Funktionsumfang ist ein Dashboard im Bühnen-Layout. Was ein Betreiber
dafür tun muss, steht unter [Umstieg auf 0.6.0](#umstieg-auf-060). 0.7.0 ergänzt die Karte `pin`
([PIN-Freigabe](#pin-freigabe)). Was geprüft ist und was nicht:

- **Oberfläche:** eine Übersicht, die Dashboard-Seite mit Raster-Ansicht für die Shell und Bühne für Wand-Tablets,
  und die Verwaltung (`?manage=1`: Dokumente mit YAML-Editor, Quellen, Rechte, Zugänge).
- **Zugänge (ab 0.5.0):** Der Reiter „Zugänge" der Verwaltung (`?manage=1&tab=accounts`) listet je Konnektor die
  gemeinsamen Zugänge und legt sie an, ändert, prüft und löscht sie. Das Formular entsteht aus dem `account_schema`
  des Konnektors; gespeichert wird beim Konnektor-Plugin selbst (dessen Routen `/accounts`), Geheimnisse liegen dort
  in Vault und werden nie zurückgegeben. Ändern darf, wer beim **Konnektor** das Recht `accounts.manage` hat
  (`plugin:lyndrix.connector.<name>:accounts.manage`); alle anderen Verwalter sehen die Liste nur lesend. Siehe
  [Zugang für einen Konnektor anlegen](#zugang-für-einen-konnektor-anlegen).
- **Geprüft:** die automatischen Tests dieses Repositorys (Schema, Rechte, Quellen, Stream, Konnektor-Vertrag,
  jede API-Route mit Berechtigung) sowie API, Stream und Oberfläche an einem echten Lyndrix-Core 1.13 – mit einer
  Instanz und mit zwei Instanzen hinter einem Verteiler, mit dem eingebauten Demo-Konnektor und mit dem
  Home-Assistant-Konnektor gegen eine nachgebaute Gegenstelle.
- **Karten-Pakete (ab 0.3.0):** Plugins der Art `card` bringen eigene Kartentypen mit (`docs/card-contract.md`).
  Geprüft an einem echten Core mit einer und mit zwei Instanzen: Anmeldung, Ablehnungen, Wegfall und Rückkehr eines
  Pakets, Neustart des Cores. Die Dashboard-Seite lädt das Bundle eines Pakets, sobald das gezeigte Dashboard eine
  seiner Karten enthält, und die Verwaltung listet die Pakete mit ihrem Zustand (Reiter „Quellen").
- **Nicht geprüft:** die Anzeige auf den Tablets selbst (Fully-Anbindung, Ladezeit, Bildrate) und Jarvis mit
  echtem Mikrofon und Lautsprecher am Gerät. Die Jarvis-Karte ist bisher nur in Chrome gegen eine nachgebaute
  Gegenstelle durchgespielt (siehe „Jarvis“). Die Karte `pin` ist nur gegen nachgebaute Gegenstellen geprüft, noch
  nicht gegen das PIN-Plugin und eine Sprachinstanz mit Freigabe.
- **Noch nicht enthalten:** Aufgaben kommen nur aus `todo`-Entities von Home Assistant, nicht aus Vikunja. Ein
  abgelaufener Timer wird angezeigt, aber nicht angesagt und nicht mit Ton gemeldet. Der Strompreis-Verlauf fehlt.
  Die Verwaltung hat noch keine Seite für die Ziele der Online-Prüfung (sie gehen über die API des Konnektors) und
  keine für persönliche Zugänge. Ein Timer wird keinem Tablet mehr zugeordnet (siehe [Tablets](#tablets)).

## Einrichtung

1. **Plugin installieren und aktivieren.** Es aktiviert sich nicht selbst (`auto_enable_on_install=False`),
   weil es ohne ein Dashboard und einen Zugang nichts anzeigen kann.
2. **Konnektor einrichten:** ein Konnektor-Plugin installieren (für Home Assistant `lyndrix.connector.ha`) und ihm
   einen Zugang geben, siehe [Zugang für einen Konnektor anlegen](#zugang-für-einen-konnektor-anlegen). Zum
   Ansehen ohne angebundenes System genügt die Einstellung `demo_connector` (Entities heißen dann `demo/…`).
3. **Dashboard anlegen:** Verwaltung öffnen (`…/dashboards?manage=1`, Recht `config:manage`), „Neues Dashboard“,
   YAML einfügen, prüfen, speichern. Vorlage für eine Wand: [`examples/dashboard.wall.yaml`](examples/dashboard.wall.yaml)
   (alle Räume, Namen und Entity-IDs darin sind erfunden). Dashboards können stattdessen aus einem Git-Repository
   oder einem Ordner kommen ([Quellen](docs/quellen.md)).
4. **Rollen zuweisen** (siehe [Berechtigungen](#berechtigungen)); Rechte je Dashboard stehen in `access.yaml`
   (Reiter „Rechte“, Vorlage [`examples/access.example.yaml`](examples/access.example.yaml)).
5. **Tablet aufrufen:** `…/apps/lyndrix-plugin-extended_dashboards/dashboards?kiosk=1&client=tablet-wohnzimmer`
   (siehe [Tablets](#tablets)).

### Zugang für einen Konnektor anlegen

Die Dashboards holen ihre Daten über **Konnektor-Plugins** (z. B. `lyndrix.connector.ha`). Ein Konnektor braucht
einen **Zugang**: Adresse und Token, mit denen er seinen Dienst abfragt. Solange keiner hinterlegt ist, zeigen die
Karten „Kein Zugang eingerichtet".

1. Konnektor-Plugin installieren und aktivieren.
2. Dem eigenen Konto beim Konnektor das Recht `accounts.manage` geben (Administratoren haben es über die Rolle des
   Konnektors).
3. In der Verwaltung den Reiter **Zugänge** öffnen (`…/dashboards?manage=1&tab=accounts`), beim Konnektor
   „Zugang hinzufügen": ID (z. B. `zuhause`), Name, die Felder des Konnektors (bei Home Assistant Adresse, Token,
   TLS-Prüfung), optional Gruppen, „Standardzugang" für alle, zu denen kein Gruppenzugang passt.
4. „Verbindung prüfen" meldet, ob Adresse und Token angenommen werden, dann speichern. Offene Dashboards
   bekommen den Zugang ohne Neuladen.

Ein Token wird nach dem Speichern nie wieder angezeigt; beim Ändern bleibt es erhalten, wenn das Feld leer bleibt.
Auf einem Dashboard ohne Zugang sehen Verwalter einen Hinweis mit Link zu diesem Reiter.

## Konfiguration

**Dashboards** sind YAML-Dokumente, eines je Dashboard: `id`, `title`, `layout` (`grid` oder `stage`), Ansichten
mit Karten, dazu die Features `night`, `safety`, `away` und `guests`. Unbekannte Schlüssel werden abgelehnt, damit
ein Tippfehler als Fehlermeldung erscheint und nicht als tote Kachel. Format, alle Karten mit ihren Feldern und die
Fehlermeldungen: [Dashboard-Format](docs/dashboard-format.md). Woher Dokumente kommen (Datenbank, Git, Ordner),
Revisionen und Konflikte: [Quellen](docs/quellen.md). Wer ein Dashboard sieht und darauf schaltet:
[Rechte je Dashboard](docs/rechte.md).

**Einstellungen** des Plugins (Plugin-Einstellungen im Core). Zugangsdaten zu Home Assistant gehören nicht hierher,
sondern zum Konnektor.

| Schlüssel | Bedeutung |
|---|---|
| `jarvis_url`, `jarvis_tokens` | Gegenstelle der Karte `jarvis` (siehe [Jarvis](#jarvis)); Tokens in Vault |
| `vikunja_url`, `vikunja_token` | für die Karte `pipeline`: Vikunja-Adresse und ein Token mit Leserecht (Vault) |
| `notify_token` | Schlüssel für den Hinweis-Webhook (siehe [Hinweise](#hinweise-per-webhook)). Leer = Webhook aus. Vault. |
| `path_roots`, `path_interval_minutes` | erlaubte Ordner und Lese-Abstand für Quellen der Art `path` |
| `demo_connector` | eingebauter Konnektor `demo` mit erfundenen Zuständen, zum Ansehen; er schaltet nichts Echtes |
| `max_streams_per_user`, `max_streams_total`, `actions_per_minute` | Grenzen je Benutzer und Instanz (siehe [API](docs/api.md), „Einstellungen“) |

### Tablets

Welche Seite ein Tablet zeigt, entscheidet seine Adresse (hinter `…/dashboards`):

| Adresse | zeigt |
|---|---|
| `?kiosk=1&client=<kennung>` | das einzige Dashboard, das das Konto des Tablets sieht, im Kiosk-Modus. Sieht es mehrere, erscheint die Übersicht; eine Auswahl dort bleibt im Kiosk-Modus und behält `client`. |
| `?dashboard=<id>&kiosk=1&client=<kennung>` | das Dashboard `<id>` im Kiosk-Modus, mit `&view=<id>` eine bestimmte Ansicht |

`client` (Kleinbuchstaben, Ziffern, `-`, `_`) ist die Kennung des Tablets; sie wird im Browser gemerkt. An ihr
hängt, welche Jarvis-Gegenstelle das Tablet bekommt (`jarvis_url`, `jarvis_tokens`). Einen eigenen Raum oder eine
eigene Kartenreihenfolge bekommt ein Tablet über eine eigene Ansicht (`&view=`) oder ein eigenes Dashboard; die
Tablet-Verwaltung der alten Wandansicht (`/tablets`) gibt es nicht mehr. Ein Timer trägt den Namen eines Tablets
nur noch, wenn es in dieser alten Liste steht; sonst startet er ohne Zuordnung und läuft auf allen Tablets gleich.

## Bedienung

- **Übersicht:** die Dashboards, die das Konto öffnen darf. Wer genau eines sieht, landet direkt darauf.
- **Dashboard:** Ansichten als Reiter mit eigener Adresse (`&view=`). Layout `grid` ist ein Raster aus Karten in
  der Shell, `stage` eine Bühne fester Größe, die als Ganzes skaliert wird; beide gehen ins Vollbild.
- **Karten:** Was eine Karte zeigt und schaltet, steht je Karte im [Dashboard-Format](docs/dashboard-format.md)
  (Räume mit Lichtpanel, Rollläden, Medien, Schnellzugriff, Kalender, Aufgaben, Timer, Hinweise, Online-Prüfung,
  Pipeline, …). Eine Karte, auf der das Konto nicht schalten darf, kommt nur lesend an.
- **Anzeige folgt dem angebundenen System:** Eine Kachel wechselt erst, wenn der Konnektor den neuen Zustand
  meldet; bis dahin ist sie abgedunkelt. Schlägt das Schalten fehl, sagt eine Meldung, dass nichts geschaltet wurde.
- **Verbindung weg:** Die letzten Werte bleiben bis zu fünf Minuten abgedunkelt stehen; Dokument und Stream werden
  mit wachsenden Abständen erneut versucht.
- **Features:** `night` (Nachtansicht: große Uhr, bis zu drei Werte, Tippen weckt), `safety` (Rauchmelder, Fenster
  und Türen; bei Rauch ein Alarm über allem), `away` („Alle weg“: nennt offene Fenster und Türen, dann laufen die
  Schritte im Core), `guests` (QR-Codes aus `image`-Entities).
- **Timer:** liegen in der Datenbank und laufen auf allen Tablets synchron; die Restzeit rechnet das Tablet mit
  der Serverzeit, eine falsch gehende Tablet-Uhr stört nicht.
- **Verwaltung** (`?manage=1`, Recht `config:manage`): Dokumente (YAML-Editor mit Prüfung beim Tippen, Revisionen),
  Quellen und Karten-Pakete, Rechte (`access.yaml`), Zugänge der Konnektoren.

## Hinweise per Webhook

Automationen und andere Dienste können auf jedem Dashboard mit einer Karte `notices` einen Hinweis-Chip öffnen
(„Waschmaschine fertig“).
Dafür `notify_token` in den Einstellungen setzen und dann:

```bash
curl -X POST "$LYNDRIX/api/plugins/lyndrix.plugin.extended_dashboards/notify" \
  -H "Authorization: Bearer $NOTIFY_TOKEN" -H "Content-Type: application/json" \
  -d '{"text": "Waschmaschine fertig", "key": "washer", "icon": "local_laundry_service", "level": "ok", "minutes": 120}'
```

| Feld | Bedeutung |
|---|---|
| `text` | 1–160 Zeichen |
| `key` | optional; derselbe Schlüssel ersetzt den alten Chip, statt einen zweiten anzulegen |
| `icon` | optional, ein Symbolname wie in den Dashboards |
| `level` | `info` (Standard), `ok`, `warn` oder `alert` |
| `room` | optional, die `id` einer Karte `room` (unbekannt → `422`) |
| `minutes` | optional; danach verschwindet der Chip von selbst (höchstens 7 Tage) |

`DELETE /notify/{key}` mit demselben Token nimmt den Chip wieder weg (z. B. wenn die Tür der Waschmaschine
aufgeht). Auf dem Tablet blendet ein Tipp auf „×“ im Popup „Hinweise“ ihn für alle Tablets aus. Höchstens
20 Chips gleichzeitig. Aus Home Assistant geht das mit einem `rest_command`:

```yaml
rest_command:
  wall_notice:
    url: "https://lyndrix.example/api/plugins/lyndrix.plugin.extended_dashboards/notify"
    method: post
    headers:
      Authorization: !secret extended_dashboards_notify_token   # "Bearer …"
    content_type: application/json
    payload: '{"text": "{{ text }}", "key": "{{ key }}", "icon": "{{ icon | default("info") }}", "level": "{{ level | default("info") }}"}'
```

## Jarvis

Die Jarvis-Karte macht das Tablet zum Mikrofon und Lautsprecher eines Jarvis-Clients, der für dieses Tablet auf
einem Server läuft. Das Tablet erkennt selbst nichts: Wake-Wort, Spracherkennung, Antwort und Sprachausgabe
passieren dort. Die Karte zeigt den Zustand (bereit, hört zu, denkt nach, spricht, Mikrofon aus), den letzten
Wortwechsel als Text und hat einen Knopf zum Stummschalten. Ist nichts eingerichtet oder die Verbindung weg,
steht dort „Jarvis offline“ mit dem Grund.

**Einrichtung:** die Karte `jarvis` in das Dashboard aufnehmen und die Gegenstelle in den Plugin-Einstellungen,
Bereich „Jarvis“, eintragen – nie im Repository und nicht in der YAML:

| Einstellung | Inhalt |
|---|---|
| `jarvis_url` | WebSocket-Adresse. Eine Vorlage für alle Tablets, `{client}` wird zur Tablet-Kennung: `wss://voice.example/jarvis/{client}`. Oder je Tablet: `tablet-a=wss://…, tablet-b=wss://…`. Nur `wss://`, ohne Query. |
| `jarvis_tokens` (Secret, Vault) | ein Token je Tablet: `tablet-a=token-a, tablet-b=token-b` |

Die Tablet-Kennung ist `?client=` aus der Kiosk-URL. Ein Tablet holt Adresse und Token über
`POST /jarvis/session` (Berechtigung `api:write`; ein reines Anzeige-Konto bekommt keinen Token, die Antwort wird
nicht zwischengespeichert). Der Token steht danach **nur** in der ersten Nachricht auf dem Socket, nie in einer
URL, damit er nicht in Proxy-Logs landet.

**Protokoll v0** (abgestimmt mit der Jarvis-Seite):

- Tablet → Server: zuerst `{"type":"hello","proto":0,"client":…,"token":…,"sample_rate":16000}`, danach
  Mikrofon-Audio als Binärframes, PCM16 little-endian, mono, 16 kHz, 20 ms (640 Byte) je Frame – auch während
  der Wiedergabe, der Server braucht es für die Echo-Sperre und das Stoppwort. Außerdem
  `{"type":"playback_done","id":…}`, `{"type":"mute","on":…}`, `{"type":"pong"}`.
- Server → Tablet: `state`, `turn` (Frage und Antwort, nur angezeigt, nirgends gespeichert), `play_start` mit
  eigener `sample_rate` je Ausgabe, Binär-Audio, `play_end`, `stop`, `ping` alle 15 s.
- `playback_done` geht erst, wenn der letzte Puffer im Lautsprecher zu Ende gespielt ist (auch für den Wake-Ton
  `cue-…`); bei `stop` sofort.
- Nach 45 s ohne Nachricht gilt die Verbindung als tot. Neu verbunden wird nach 1, 2, 5, 10, 30 s. **Nicht**
  automatisch nach 4400 (Protokoll), 4401 (Token abgelehnt) und 4409 (ein anderes Gerät mit derselben Kennung
  hat übernommen) – dann zeigt die Karte den Fehler und „Neu verbinden“. Ein Mikrofon ohne Freigabe ebenso.

**Im Browser:** `getUserMedia` mit `echoCancellation`, `noiseSuppression` und `autoGainControl`. Ein
AudioWorklet mittelt das Mikrofon auf dem Audio-Thread auf 16 kHz herunter und gibt 20-ms-Frames ab; der
Haupt-Thread reicht sie nur weiter. Wiedergabe und Aufnahme teilen sich einen `AudioContext`. Jarvis läuft so
lange, wie eine Ansicht mit der Karte offen ist, auch hinter Nachtansicht und Raum-Popup; die Nachtansicht zeigt
den Zustand in der Fußzeile. Stummschalten gilt je Tablet und übersteht ein Neuladen.

**Fully Kiosk:** Mikrofon-Freigabe (Web Content Settings → „Enable Microphone Access“) und „Autoplay Videos“
einschalten. Ohne Autoplay startet der Browser Audio erst nach einer Berührung; bis dahin hört Jarvis auch
nichts, und die Karte bittet um einen Tipp.

## PIN-Freigabe

Die Karte `pin` gibt den Sprachassistenten eines Tablets für wenige Minuten frei. Geprüft wird die PIN nicht von
diesem Plugin, sondern vom Plugin `lyndrix.plugin.pin_approval`; die Karte ist nur dessen Oberfläche und die Brücke
zur Sprachverbindung.

**Voraussetzungen:**

| was | wofür |
|---|---|
| Plugin `lyndrix.plugin.pin_approval`, eingerichtet und eingeschaltet | prüft die PIN und stellt die Freigabe aus |
| Lyndrix-Shell ab 1.11.0 | liefert das Ziffernfeld (`PinDialog`) |
| Jarvis wie oben eingerichtet, Sprachinstanz mit Freigabe-Unterstützung | nimmt die Freigabe an |
| Tablet-Kennung `?client=` | muss beim PIN-Plugin als Tablet eingetragen sein |
| Konto des Tablets | Schaltrecht der Ansicht, `api:write` dieses Plugins (Jarvis-Sitzung) und das Freigabe-Recht des PIN-Plugins |

Fehlt etwas davon, sagt die Karte, was fehlt, und bietet kein Entsperren an. Die Karte startet die
Sprachverbindung wie die Karte `jarvis` (Mikrofon, Wake-Wort); beide teilen sich eine Verbindung.

**Ablauf:** „Mit PIN freigeben“ öffnet das Ziffernfeld der Shell. Die Länge der Eingabe wird nicht angezeigt, ohne
Eingabe schließt es nach 30 s. Nach der PIN zeigt die Karte die Restzeit und diese Knöpfe:

- **Tippen und sprechen:** genau ein Satz wird aufgenommen. Der erkannte Satz erscheint auf der Karte und geht
  erst mit **Senden** an den Assistenten; **Verwerfen** löscht ihn.
- **Rückfragen** eines laufenden Auftrags erscheinen mit **Erlauben** und **Ablehnen**. Der Text steht immer ganz
  über den Knöpfen (passt er nicht in die Karte, scrollt die Karte), und die Knöpfe reagieren erst kurz nach dem
  Erscheinen, damit ein Tipp, der etwas anderem galt, nichts bestätigt. Der Text erscheint mit seinen
  Zeilenumbrüchen und streng von links nach rechts, damit auch rechtsläufige Buchstaben nichts umordnen.
- Die Antwort ist an den angezeigten Text gebunden: Die Sprachinstanz schickt mit der Rückfrage eine `qid` (SHA-256
  des Texts), die Karte sendet genau die `qid` der angezeigten Rückfrage zurück. Kommt zum selben Auftrag eine neue
  Rückfrage, ersetzt sie die alte mit einem Hinweis, und die Knöpfe sind wieder kurz gesperrt. **Nur ablehnen**
  lässt sich eine Rückfrage ohne gültige `qid`, mit unsichtbaren Zeichen oder Steuerzeichen oder über 8000 Zeichen.
  Ein erkannter Satz über 2000 Zeichen lässt sich nur verwerfen.
- **Sperren** beendet die Freigabe auf dieser Sprachverbindung sofort und meldet sie beim PIN-Plugin als widerrufen.

Während die Sprachinstanz aufnimmt, denkt oder spricht, ist **Tippen und sprechen** gesperrt; beginnt nach einem
Tipp binnen 4 s keine Aufnahme, gibt die Karte den Knopf wieder frei.

Nichts davon passiert ohne Tipp. Die Freigabe endet außerdem

- mit Ablauf der Zeit,
- beim Ausschalten des Mikrofons und beim Abriss der Sprachverbindung,
- bei **jedem Wechsel der Ansicht** (auch zwischen Bühne und Raster): Die Karten werden neu aufgebaut und die
  Sprachverbindung wird getrennt,
- wenn die Karte beim Abfragen sieht, dass das PIN-Plugin abgeschaltet wurde (innerhalb von 30 s).

**Grenzen des Widerrufs:** Der Widerruf beim PIN-Plugin (`DELETE`, auch **Widerrufen** nach einem Neuladen oder
durch die Verwaltung) erreicht weder die Sprachinstanz noch den Dispatch. Eine laufende Freigabe endet dort nur durch
**Sperren** auf derselben Verbindung, mit dem Ende der Verbindung oder mit Ablauf der kurzen Laufzeit.

Solange eine Freigabe läuft, setzt die Nachtansicht aus, damit Rückfrage und **Sperren** nicht verdeckt werden. Nach
zu vielen Fehleingaben auf allen Tablets zusammen (oder an einem Tag) meldet das PIN-Plugin eine Gesamtsperre; die
Karte zeigt dann ohne Countdown „Gesperrt, bis ein Admin entsperrt“.

**Karten-Pakete sind voll vertrauenswürdiger Code.** Sie laufen im selben JavaScript-Kontext wie diese Karte und
können auf einem Tablet die PIN-Eingabe und den Sprach-Socket samt Ticket mitlesen und selbst Nachrichten darauf
senden. Das gilt ebenso für jedes andere Plugin-Bundle in der Shell. Installiere auf Instanzen mit PIN-Freigabe nur
Code, dem du das anvertraust.

PIN und Ticket speichert die Karte nirgends und protokolliert sie nicht: Die PIN geht an das PIN-Plugin, das Ticket
von dort direkt in den Socket.

**Nachrichten auf dem Jarvis-Socket** (zusätzlich zum Protokoll v0):

- Server → Tablet: `session` (`nonce`, nach der Anmeldung), `elevated` (`until`, Unix-Sekunden), `elevation_ended`
  (`reason`: `expired`, `locked`, `reconnect`, `muted`, `rejected`), `elevated_transcript` (`id`, `text`),
  `elevated_approval` (`task_id`, `qid`, `text`).
- Tablet → Server: `elevate` (`grant`), `lock`, `talk`, `send` (`id`), `cancel` (`id`), `decide` (`task_id`, `qid`,
  `decision`: `approve` oder `deny`).

Schickt der Server 5 s nach der Anmeldung kein `session`, zeigt die Karte „Die Sprachinstanz unterstützt das noch
nicht.“

## Berechtigungen

| Berechtigung | erlaubt |
|---|---|
| `plugin:lyndrix.plugin.extended_dashboards:api:read` | Dashboards sehen, Zustände und Stream lesen |
| `plugin:lyndrix.plugin.extended_dashboards:api:write` | schalten, Timer starten und beenden |
| `plugin:lyndrix.plugin.extended_dashboards:config:manage` | Quellen, Dokumente und Rechte verwalten |

Rollen des Plugins: `admin` (alles), `tablet` (lesen und schalten), `viewer` (nur lesen). Darüber hinaus schränken
die Rechte je Dashboard ein ([Rechte je Dashboard](docs/rechte.md)). Jede Route prüft ihre Berechtigung selbst;
ein Test schlägt fehl, sobald eine Route ohne Prüfung dazukommt. Ausnahmen sind der Stream (`EventSource` kann
keinen `Authorization`-Header senden, deshalb holt die Oberfläche mit `POST /dashboards/{id}/stream/ticket` ein
signiertes Ticket, 60 Sekunden gültig, und öffnet damit `GET /dashboards/{id}/stream`) und der Hinweis-Webhook
(`notify_token`).

## Kiosk-Betrieb

`?kiosk=1` legt das Dashboard über die gesamte Seite (über Navigation und Kopfzeile der Shell) und nimmt den
Weg hinaus weg: kein „Zurück“, kein Verlassen des Vollbilds; zwischen den Ansichten lässt sich weiter wechseln.
Ein Tablet, das vor dem Server startet oder die Verbindung verliert, versucht es von selbst erneut. Das ist eine
Lösung **im Plugin** und ändert nichts an lyndrix-ui: Die Shell wird weiterhin geladen und nur überdeckt.

Zwei Dinge gehören eigentlich in Core und Shell und sind hier **nur beschrieben, nicht umgesetzt** – beide
brauchen eine eigene Freigabe:

1. **Kiosk-Modus der Shell** (`?kiosk=1` in lyndrix-ui): Die Shell lässt Navigation und Kopfzeile ganz weg
   und lädt nur das Plugin. Das spart auf den Tablets Ladezeit und Speicher.
2. **Tablet-Anmeldung über einen API-Schlüssel mit begrenztem Umfang:** Heute meldet sich ein Tablet einmalig
   mit einem normalen Lyndrix-Konto an, das nur die Rolle `tablet` hat. Sauberer ist ein Schlüssel je Tablet,
   der nur die beiden Berechtigungen `api:read` und `api:write` dieses Plugins trägt und einzeln widerrufen
   werden kann.

### Fully Kiosk Browser

Die Nachtansicht nutzt, wenn vorhanden, die JavaScript-Schnittstelle von Fully (`fully.setScreenBrightness`,
`fully.bind('onMotion', …)`): Helligkeit auf `brightness` des Features `night`, Bewegung weckt das Dashboard. Dafür in Fully
„Enable JavaScript Interface“ und die Bewegungserkennung einschalten. Ohne Fully passiert nichts davon, das
Dashboard läuft trotzdem. **Auf einem Gerät ist das noch nicht ausprobiert.**

## Umstieg

### Umstieg auf 0.6.0

0.6.0 entfernt die Wandansicht, die das Plugin vom Wall Dashboard geerbt hatte. Ihr Funktionsumfang ist seit 0.4.0
ein Dashboard im Bühnen-Layout (`layout: {type: stage}`), das aus der alten Konfiguration erzeugt wird.

**Was entfällt**

- die alte Oberfläche samt Einrichtungsseite und die Adresse `?legacy=1` (der Parameter wird ignoriert),
- die Einstellungen `ha_url`, `ha_token`, `ha_verify_tls` und `demo_mode`,
- die Routen der alten Wand (unten mit ihrem Ersatz),
- die Tablet-Verwaltung (`GET/PUT/DELETE /tablets`): Raum und Kachel-Reihenfolge je Tablet gibt es nicht mehr,
- in `GET /status` die Felder `configured`, `config_etag`, `config_errors`, `ha`, `streams`, `entities_*` und die
  Home-Assistant-Angaben unter `settings`.

| Alte Route | Ersatz |
|---|---|
| `GET /config` | `GET /dashboards/{id}` |
| `GET /config/raw`, `POST /config/validate`, `PUT /config` | `GET`/`PUT /documents/{quelle}/{pfad}`, `POST /documents/validate` (oder die Verwaltung) |
| `GET /state`, `POST /stream/ticket`, `GET /stream` | `POST /dashboards/{id}/stream/ticket`, `GET /dashboards/{id}/stream` |
| `POST /action` | `POST /dashboards/{id}/action` |
| `GET /tasks`, `GET /calendar`, `GET /image/{entity}` | `POST /dashboards/{id}/query` |
| `POST /away` | `POST /dashboards/{id}/away` |
| `GET /admin/status`, `GET /admin/pipeline` | `GET /dashboards/{id}/cards/{card_id}/data` |
| `GET /tablets`, `PUT /tablets/{id}`, `DELETE /tablets/{id}` | kein Ersatz |

Unverändert bleiben `GET /status` (übrige Felder), `POST /jarvis/session`, `/timers`, `/notices` und der Webhook
`/notify`.

**Was ein Betreiber tun muss**

1. **Zugang zu Home Assistant:** Er steht nicht mehr in den Plugin-Einstellungen. Das Konnektor-Plugin
   `lyndrix.connector.ha` installieren und im Reiter „Zugänge“ einen Zugang anlegen
   ([Anleitung](#zugang-für-einen-konnektor-anlegen)). Wer die Dashboards seit 0.4.0 nutzt, hat das bereits.
2. **Dashboard:** Wer seit 0.4.0 das Dashboard `wall` hat, muss nichts tun. Eine Installation, die nur das alte
   Dokument `wall.legacy.yaml` hat, bekommt daraus beim ersten Start mit 0.6.0 einmalig das Dokument `wall.yaml`
   (Dashboard `wall`). Danach ist `wall.yaml` ein Dokument wie jedes andere und wird in der Verwaltung bearbeitet;
   Änderungen am alten Dokument sind nicht mehr möglich.
3. **Tablets:** Die Adresse `…/dashboards?kiosk=1&client=<kennung>` bleibt gültig. Sie zeigt jetzt das Dashboard,
   das das Konto des Tablets sieht, im Kiosk-Modus (siehe [Tablets](#tablets)). Sieht das Konto mehrere
   Dashboards, `&dashboard=<id>` ergänzen.
4. **Aufrufer der alten Routen** (Skripte, Automationen) auf den Ersatz oben umstellen. Der Webhook `/notify` ist
   nicht betroffen.
5. **Demo:** statt `demo_mode` die Einstellung `demo_connector` und Entities der Form `demo/…`.

**Was liegen bleibt.** Das Plugin löscht beim Upgrade nichts:

- Das Dokument `wall.legacy.yaml` bleibt gespeichert. Die Verwaltung zeigt es unter „Dokumente“ als „wird nicht
  mehr unterstützt“; dort lässt es sich ansehen und löschen. Es wird nicht mehr gelesen.
- Die Tabelle `extended_dashboards_tablets` bleibt mit ihren Zeilen bestehen. Geschrieben wird sie nicht mehr; nur
  ein Timer liest noch den Namen eines dort eingetragenen Tablets.
- Die Werte der entfernten Einstellungen (`ha_url`, `ha_token`, `ha_verify_tls`, `demo_mode`) bleiben in Vault
  bzw. den Einstellungen des Plugins liegen und werden ignoriert. Wer das Token nicht mehr braucht, widerruft es
  in Home Assistant.
- Die Markierungen der einmaligen Schritte in `extended_dashboards_meta`.

### Umstieg vom Wall Dashboard

Dies ist ein **neues Plugin** (`lyndrix.plugin.extended_dashboards`), kein Update von
`lyndrix.plugin.wall_dashboard`. Beim ersten Start übernimmt es einmalig die Daten des alten Plugins aus dessen
Tabellen `wall_dashboard_config`, `_tablets`, `_timers` und `_notices`:

- Konfiguration (nur, wenn noch kein Dokument `wall.legacy.yaml` existiert; daraus entsteht im selben Start das
  Dashboard `wall`), Tablets (je `client_id`, vorhandene bleiben), laufende Timer (dem Tablet über die `client_id`
  zugeordnet) und nicht abgelaufene Hinweise (vorhandene `key` bleiben).
- Fertige Timer und abgelaufene Hinweise werden nicht kopiert. Die alten Tabellen bleiben unverändert; das alte
  Plugin kann weiterlaufen und danach deinstalliert werden.
- Der Vorgang läuft in einer Transaktion unter der Bootstrap-Sperre des Cores und setzt die Markierung
  `migrated_from_wall_dashboard` (Zeitpunkt und Anzahlen); danach läuft er nie wieder. Die Markierung steht in
  `GET /status` unter `migration`.

**Nicht übernommen werden die Einstellungen und Tokens** (`jarvis_*`, `vikunja_*`, `notify_token`): Sie liegen in
Vault je Plugin-ID und müssen in den Einstellungen des neuen Plugins neu eingetragen werden; der Zugang zu Home
Assistant gehört zum Konnektor (siehe oben). Ebenso ändern sich die Seite
(`/apps/lyndrix-plugin-extended_dashboards/dashboards`), die API-Pfade
(`/api/plugins/lyndrix.plugin.extended_dashboards/…`, auch für `POST /notify` in Automationen), die Berechtigungen
(`plugin:lyndrix.plugin.extended_dashboards:…`) und die Rollenzuweisungen. Ein Tablet speichert seine Kennung im
Browser neu: einmal mit `?client=<id>` aufrufen.

## Wie es gebaut ist

```
entrypoint.py            Manifest, setup(), teardown(), health()
app/model/               Dokumente und Dashboards (Schema, Prüfung), Kartenschemas, Tabellen, einmalige Übernahmen
app/logic/               sources.py (Quellen, Dokumente), catalog.py, host/ (Rechte, Streams, Schalten),
                         connectors/ (Host-Seite des Konnektor-Vertrags, Demo-Konnektor), cardpacks.py,
                         service.py (Timer, Hinweise, Jarvis-Einstellungen), card_data.py (checks, pipeline)
app/api/                 router.py (Status, Jarvis, Timer, Hinweise), dashboards.py, sources.py – je Route eine Berechtigung
app/ui/react/            Oberfläche; Build nach app/ui/static/ui_bundle.js und ui_manage.js (Verwaltung, wird bei Bedarf geladen)
locales/                 extended_dashboards.en.json (Quelle), extended_dashboards.de.json
examples/                dashboard.wall.yaml, access.example.yaml (erfunden)
dev/                     lokale Vorschau ohne Core und ohne angebundenes System
tests/                   pytest; tests-ui/ Tests der Oberfläche
```

- **Konnektoren:** `app/logic/connectors/` ist die Host-Seite des Bus-Vertrags mit Konnektor-Plugins (Zugänge,
  Zustandsspeicher je Zugang, Verbinden bei Bedarf, geprüfte Aktionen), dazu ein Demo-Konnektor (Einstellung
  `demo_connector`) und unter `app/testing/` eine Prüf-Suite für Konnektor-Autoren. Das Plugin selbst hält keine
  Verbindung zu Home Assistant. Siehe [Konnektoren schreiben](docs/connector-contract.md).
- **Dashboard-Host:** `app/logic/host/` und `app/api/dashboards.py` verbinden Katalog, Rechte und Konnektoren zu
  den Routen `/dashboards…` mit eigenem Live-Stream je Ansicht (Server-Sent Events; Änderungen werden 150 ms
  gesammelt). Abonniert werden genau die Entities der offenen Ansicht und der Features, nie eine ganze Instanz.
- **Positivlisten:** Geschaltet wird nur eine Entity, die in einem Dashboard steht, mit einer Aktion, die das
  Schema ihrer Karte erlaubt; `actions`, `readonly` und `confirm` schränken weiter ein. Tokens und Bild-Adressen
  mit Token in Attributen werden nie weitergegeben.
- **Dokumente:** `content` ist immer die letzte gültige Fassung, `revision` steigt nur bei geändertem Inhalt, der
  ETag ist der SHA-256 des Inhalts.
- **Cluster:** Quellen, Dokumente, Timer und Hinweise liegen in der gemeinsamen Datenbank (Tabellen
  `extended_dashboards_sources`, `_documents`, `_document_revisions`, `_meta`, `_timers`, `_notices`; dazu die nicht
  mehr geschriebene `_tablets`); Änderungen gehen als Bus-Ereignis an die anderen Instanzen. Den Abgleich der
  Quellen macht genau eine Instanz (Lease).

### API

Was alle Dashboards teilen:

| Methode und Pfad | Berechtigung | Zweck |
|---|---|---|
| `GET /status` | read | Zustand des Plugins, des Katalogs und des Dashboard-Hosts |
| `GET /timers`, `POST /timers`, `DELETE /timers/{id}` | read / write | Timer |
| `GET /notices`, `DELETE /notices/{id}` | read / write | Hinweise lesen, ausblenden |
| `POST /notify`, `DELETE /notify/{key}` | `notify_token` | Hinweis-Webhook für Automationen und Dienste |
| `POST /jarvis/session` | write | Jarvis-Adresse und Token dieses Tablets (`?client=`, `no-store`) |

Alle weiteren Routen (`/dashboards…`, `/connectors`, `/cards`, `/access`, `/documents…`, `/sources…`) beschreiben
[API der Dashboards](docs/api.md) und [Quellen](docs/quellen.md).

### Performance

Die Zielgeräte sind zwei ältere 10-Zoll-Tablets. Daraus folgen Regeln, die beim Weiterbauen gelten:

- Kein `backdrop-filter`, kein Blur, keine Hintergrundfotos. Der Glas-Look ist eine halbtransparente Fläche
  mit Verlauf.
- Übergänge und Animationen nur über `transform` und `opacity`. Auch der Hintergrund: Seine Lichtfelder werden
  einmal gezeichnet und danach nur verschoben.
- Der Zustand liegt in einem kleinen externen Store. Jede Kachel liest mit `useSyncExternalStore` nur ihre
  eigenen Entities: Eine Lichtänderung rendert eine Kachel neu, nicht die Seite. Die Uhr rendert einmal je Minute.
- Keine Chart- und keine Animationsbibliothek. Icons sind eine feste Teilmenge von lucide im Bundle, es wird
  keine Icon-Schrift geladen. Das Farbrad ist `@uiw/react-color-wheel` (Version fest gepinnt); es nutzt das React
  der Shell über einen kleinen Ersatz für `react/jsx-runtime` (`lib/jsx-runtime.ts`), es kommt keine zweite
  React-Kopie ins Bundle.
- Die Bühne hat eine feste Größe (`layout.width` × `layout.height`, z. B. 1280 × 800) und wird als Ganzes skaliert;
  lange Texte werden mit „…“ gekürzt, nichts bricht um.
- **Die Verwaltung ist eine zweite Datei.** `ui_manage.js` (Dokumente, Editor, Quellen, Rechte, Zugänge) wird erst geladen,
  wenn `?manage=1` geöffnet wird; die Wandtablets laden und parsen sie nie. Der Loader im Hauptbündel
  (`dash/entry/loader.tsx`) leitet die Adresse aus der eigenen Script-Adresse ab (`document.currentScript.src`,
  beim Auswerten festgehalten, `?v=` bleibt erhalten) und lädt die Datei einmal je Seite; schlägt das fehl, gibt es
  einen Fehlerzustand mit „Erneut versuchen“. API-Client, Stores, Sheet und Icons kommen aus dem Hauptbündel
  (ein globales Objekt, `dash/entry/expose.ts`), nicht doppelt.
- **Bundle-Budgets:** `ui_bundle.js` 95 KB gzip (aktuell rund 77 KB), `ui_manage.js` 40 KB gzip (aktuell rund 36 KB).
  `npm run size` bricht ab, wenn eines überschritten ist. `npm run build` baut beide Dateien; beide sind
  eingecheckte Build-Ausgaben.

Zeit bis zur ersten Anzeige, Bildrate beim Öffnen des Popups und CPU-Last von Fully im Leerlauf sind noch am
Gerät zu messen.

## Entwicklung

```bash
# Backend
pip install -r requirements-dev.txt
pytest                      # im Core-Container: PYTHONPATH=/app pytest
ruff check . && black --check . && mypy

# Oberfläche
npm install
npm run typecheck
npm test                    # Tests der Oberfläche (tests-ui/, Node-Testläufer über scripts/run-tests.mjs)
npm run build               # schreibt app/ui/static/ui_bundle.js und ui_manage.js (werden mit eingecheckt)
npm run size

# Vorschau ohne Core und ohne angebundenes System (nur auf dem eigenen Rechner erreichbar)
pip install uvicorn
npm run preview:build
python dev/serve.py         # http://127.0.0.1:8765/?lang=de  (Wand: ?dashboard=wall&kiosk=1)
python dev/serve.py --empty         # ohne Dokumente: die leere Übersicht
python dev/serve.py --role viewer   # Konto, das nur lesen darf
python dev/serve.py --jarvis        # mit nachgebauter Jarvis-Gegenstelle (dev/fake_jarvis.py), ?client=tablet-preview
```

Die Vorschau startet die echte Plugin-API mit dem Demo-Konnektor auf einer SQLite-Datenbank im Speicher;
`core.api` ersetzt dabei derselbe schmale Stellvertreter wie in den Tests (`tests/core_stub.py`). Die Zustände
des Demo-Konnektors sind je Entity erfunden und passen nicht zueinander (eine Gruppe kann „aus“ zeigen, während
eine ihrer Lampen an ist). Die Daten der Karten `checks` und `pipeline` sind in der Vorschau fest vorgegeben.

Texte: `locales/extended_dashboards.en.json` ist die Quelle, `…de.json` die Übersetzung; Platzhalter als `{{name}}`.
Code und Kommentare sind englisch, diese Dokumentation deutsch.
