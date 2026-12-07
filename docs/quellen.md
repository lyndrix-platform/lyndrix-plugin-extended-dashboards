# Quellen

Dashboards sind YAML-Dokumente (Format: `dashboard-format.md`). Sie kommen aus **Quellen**. Ausgeliefert wird
**immer aus der Datenbank**: jede Quelle wird eingelesen, geprüft und als Revision abgelegt. Eine Quelle ist
also nur der Ort, an dem Sie Dokumente pflegen — nicht der Ort, aus dem die Tablets lesen.

| Typ | Gelesen von | Schreiben aus Lyndrix | Cluster |
|---|---|---|---|
| `db` | Datenbank (Bearbeitung direkt dort) | ja, mit Versionsverlauf | überall gleich |
| `git` | Repository über die Git-Komponente des Cores | nur wenn der Schlüssel pushen darf | eine Instanz holt ab (Lease) |
| `path` | Ordner im Dateisystem des Cores | ja, wenn beschreibbar | nur mit geteiltem Speicher sinnvoll |

Die Quelle `local` (Typ `db`) ist eingebaut: sie kann weder gelöscht noch umgewandelt werden.

## Was gelesen wird

- `*.yaml` und `*.yml` **direkt im Ordner** der Quelle (bei `git`: im Unterordner `subdir`). Unterordner werden
  nicht durchsucht; alles andere wird ignoriert.
- Höchstens **200 Dateien**, jede höchstens **128 KiB**, UTF-8. Mehr als 200 Dateien lassen den ganzen Abruf
  scheitern (nichts wird gelöscht); eine zu große Datei ist ein Fehler dieses einen Dokuments.
- `access.yaml` im Wurzelordner der Quelle ist das Rechte-Dokument der Quelle (Art `access`), jede andere Datei
  ein Dashboard (Art `dashboard`).
- Symbolische Links werden **nie** verfolgt — weder auf Dateien noch (bei `git`/`path`) auf Ordner, die aus dem
  erlaubten Bereich herausführen. Ein verlinktes Dokument wird als nicht lesbar gemeldet.

## Quellentypen einrichten

Quellen entstehen in der Oberfläche oder über `POST /sources`. Der Name ist ein Slug (`a-z`, `0-9`, `-`, `_`,
höchstens 48 Zeichen).

**`path`** — `{"path": "/absoluter/ordner"}`. Der Ordner muss unter einem **erlaubten Wurzelordner** liegen
(Einstellung unten). Der Pfad wird mit `realpath` aufgelöst; liegt das Ergebnis außerhalb (auch über `..` oder
einen Link), wird die Quelle abgelehnt, beim Anlegen wie bei jedem Lesen. Schreiben geschieht in eine
Temporärdatei im selben Ordner, die danach atomar umbenannt wird. „Schreibbar?“ ist eine echte Probe (Datei
anlegen und löschen).

**`git`** — `{"url", "branch" (Standard main), "subdir" (Standard leer), "interval_minutes" (5–1440, Standard 15),
"auth_type": "none" | "token" | "ssh"}`.

- Erlaubt sind nur `https://…`, `ssh://…` und `git@host:pfad`. Abgelehnt werden `file:`, lokale Pfade,
  Hilfsprotokolle wie `ext::`, Zugangsdaten in der Adresse und alles, was mit `-` beginnt.
- `subdir` ist ein relativer Ordner ohne `..`.
- Der Core klont in sein eigenes Git-Verzeichnis (`GIT_STORAGE_DIR`, Standard `/data/storage/git_repos`); der
  Verzeichnisname enthält den Quellennamen und eine Prüfsumme der Adresse, eine geänderte Adresse landet also in
  einem frischen Verzeichnis. Das alte bleibt liegen, bis es jemand entfernt.
- Der Abruf läuft alle `interval_minutes` und auf Knopfdruck („Jetzt abrufen“).

`git` und `path` kennen zusätzlich `"allow_group_mapping": true|false` (Standard `false`): ob `auto_map_groups`
aus einer `access.yaml` dieser Quelle wirkt (siehe [Rechte je Dashboard](rechte.md#automatische-gruppenzuordnung-auto_map_groups)).
Ändern meldet die Rechte sofort neu an.

## Zugangsdaten für Git

Token (`https`) und SSH-Schlüssel (PEM, `ssh`) liegen **nur in Vault**, im Geheimnis des Plugins unter dem
Schlüssel `edash_source_secret.<quellenname>`. Sie stehen nie in der Tabelle der Quellen, werden von keiner
Schnittstelle zurückgegeben (es gibt nur `has_secret: true/false`) und stehen in keinem Log.

- Beim Anlegen oder Ändern: Feld `secret`. Fehlt es, bleibt der gespeicherte Wert; `null` löscht ihn.
- Beim Abruf, Schreiben und Prüfen geht der Wert im Speicher an die Git-Komponente des Core (Ereignis
  `git:sync`, `git:commit_push`, `git:check_write`, Feld `secret_value`; nur in diesem Prozess, nie im Cluster
  weitergereicht). Fehlertexte werden vom Wert bereinigt.
- Ein Token sollte nur auf das eine Repository und, wenn es nur lesen soll, nur lesend berechtigt sein.

## Schreiben aus Lyndrix

- **Vorab prüfen:** „Schreibzugriff prüfen“ (`POST /sources/{name}/check-write`) speichert das Ergebnis in
  `Source.writable` und, bei „nein“, den Grund. Bei `git` bedeutet „ja“ nur: Der Server nimmt den Schlüssel für
  einen Push an. Branch-Schutz, Hooks und Pflicht-Reviews erkennt die Prüfung nicht; ein Push kann also trotzdem
  scheitern.
- **Speichern** prüft zuerst das Dokument. Ein ungültiges Dokument wird nie gespeichert, die Meldungen (Pfad,
  Zeile, Spalte) kommen zurück. Beim Speichern gibt der Editor die Revision (oder den Hash) mit, die er
  bearbeitet hat; stimmt sie nicht mehr, gibt es einen **Konflikt** statt eines Überschreibens.
- **`git`:** Der Abruf läuft vor dem Speichern, dann Commit mit dem angemeldeten Benutzer als Autor und Push auf
  den Zweig der Quelle. Die E-Mail-Adresse des Autors ist unzustellbar (`…@users.invalid`), weil der Core sie
  Plugins nicht gibt. **Nur nach erfolgreichem Push** wird die neue Revision übernommen. Scheitert der Push, wird
  der Checkout durch einen frischen Abruf zurückgesetzt, die alte Revision bleibt gültig, und der Editor zeigt den
  Grund; der Rohtext der Git-Meldung (kann Kontonamen nennen) wird nur Superadmins gezeigt.
- **`db`:** Jede neue Revision wird in `extended_dashboards_document_revisions` festgehalten (die letzten 20 je
  Dokument); eine ältere Revision lässt sich wiederherstellen (sie wird eine neue Revision, der Verlauf wird nie
  umgeschrieben). `git` hat seinen Verlauf in git, `path` hat keinen.

## Ungültige Dokumente

Ein Dokument, das die Prüfung nicht besteht, **ersetzt die letzte gültige Revision nicht**. Es wird in der
Oberfläche mit Fehlern (Pfad, Zeile, Spalte, Meldung) und Zeitpunkt angezeigt, ebenso in `GET /documents` und
(ohne Einzelheiten) in `/status`. Der Hash des abgelehnten Textes wird gemerkt: Eine unveränderte kaputte Datei
wird beim nächsten Abruf weder neu geprüft noch neu gemeldet. War ein Dokument noch nie gültig, steht es nur als
Fehler in der Liste.

- **Verschwundene Dateien** entfernen ihr Dokument. Das ist ein ausdrückliches, protokolliertes Ergebnis des
  Abrufs und steht im Bericht (`removed`). Eine Ausnahme: Findet ein Abruf gar keine Datei mehr, bleiben die
  gespeicherten Dokumente stehen (Schutz vor einem ausgehängten Share); dann gezielt löschen.
- **Doppelte Dashboard-`id`** über alle Quellen: Es gewinnt das Dokument der Quelle, die zuerst angelegt wurde
  (danach nach Pfad); das andere wird als Problem „duplicate_id“ gemeldet und nicht ausgeliefert. Beim Speichern in
  Lyndrix wird eine bereits vergebene `id` abgelehnt.
- Ändert sich die Menge der Kartentypen, werden gespeicherte Dokumente neu geprüft; eines, das nicht mehr gültig
  ist, wird nicht ausgeliefert und als Problem „invalid“ gemeldet.

## Dokument-API für den Editor

Alle Routen verlangen `config:manage`. Die Beispiele sind erfunden.

- **`writable` ist dreiwertig** (`GET /documents/{source}/{path}`, wie in `GET /sources`): `true`, `false` oder
  `null` = der Schreibzugriff einer `git`- oder `path`-Quelle wurde noch nie geprüft. `null` heißt nicht
  „schreibgeschützt“: Ein Speichern prüft dann selbst. `db`-Quellen melden immer `true`.

  ```json
  {"source": "team", "path": "tech.yaml", "writable": null, "has_history": false}
  ```

- **Abgelehnter Text:** Hat ein Dokument einer `git`- oder `path`-Quelle einen `error`, ist `content` die letzte
  gültige Revision (oder `""`). Der Text, auf den sich die Fehler beziehen, steht nicht in der Datenbank, nur sein
  Hash. `rejected_content` liest deshalb die eine Datei von der Platte (gleicher sicherer Leser wie der Abruf: keine
  Links, Größengrenze, UTF-8, nur unterhalb der Quelle) und liefert sie **nur, wenn ihr Hash dem gemerkten
  `rejected_hash` entspricht** — dann passen die Zeilennummern der Fehler. Sonst (Datei seither geändert, nicht
  lesbar, zu groß, ein Link, `db`-Quelle, kein Fehler) ist er `null`; `rejected_hash` bleibt gesetzt, solange es
  einen Hash gibt. Die Route ruft weder einen Abruf noch Git auf und nimmt die Quellensperre nicht, sie liest nur,
  was auf der Platte liegt.

  ```json
  {"content": "", "revision": 0, "rejected_content": "id: [broken\n", "rejected_hash": "9f2c…e1",
   "error": [{"path": "", "line": 1, "column": 5, "code": "yaml_syntax", "level": "error", "message": "…"}]}
  ```

- **Konflikt:** Eine Antwort `409 conflict` (Speichern, Löschen, Wiederherstellen, `PUT /access`) nennt den Stand
  des Servers in `error.current`, damit der Editor ohne weiteres Laden vergleichen kann. `revision` ist `null`,
  wenn es das Dokument nicht (mehr) gibt.

  ```json
  {"error": {"code": "conflict", "message": "…", "current": {"revision": 4, "content_hash": "ab12…ff"}}}
  ```

- **`level` auf jeder Meldung:** `"error"` oder `"warning"`, zusätzlich zu `path`, `line`, `column`, `message`,
  `code`. Gilt für `POST /documents/validate`, die `issues` eines abgelehnten Speicherns, die gespeicherten
  `error`-Listen und `rejected` im Abrufbericht. Ältere gespeicherte Meldungen ohne Stufe werden beim Lesen zu
  `error` (es wird nichts migriert).

- **Warnungen:** `POST /documents/validate` liefert in `issues` auch Warnungen (`level: "warning"`); `ok` bedeutet
  weiterhin „keine Fehler“. Für ein Dashboard kommt `permission_undeclared` je Verweis auf ein Recht, das nach
  dem Katalog niemand deklariert (kein Zugriffsdokument einer Quelle, kein reserviertes Recht des Plugins; dieselbe
  Entscheidung wie bei der Anmeldung der Rechte). Das Dashboard funktioniert trotzdem: Das Plugin legt das Recht
  automatisch mit einem erzeugten Namen an. Ein erfolgreiches `PUT /documents/…` liefert dieselben Warnungen als
  `warnings` (auch `[]`); ein abgelehntes enthält keine.

  ```json
  {"ok": true, "summary": {"id": "tech"}, "issues": [{"path": "access.view", "line": 11, "column": 9,
   "level": "warning", "code": "permission_undeclared",
   "message": "dashboard 'tech' uses the permission 'dash.example.view', which no access document declares; …"}]}
  ```

## Einstellungen des Plugins

| Schlüssel | Bedeutung |
|---|---|
| `path_roots` | Erlaubte Wurzelordner für `path`-Quellen, absolute Pfade, durch Komma getrennt. Leer: nur `<STORAGE_DIR>/plugins/lyndrix.plugin.extended_dashboards/sources`. |
| `path_interval_minutes` | Wie oft `path`-Quellen neu gelesen werden (1–1440, Standard 5). |

## Cluster

- Die gespeicherten Dokumente liegen in der gemeinsamen Datenbank; jede Instanz liefert dieselben Revisionen.
- Der regelmäßige Abruf läuft auf **genau einer Instanz** (Lease `extended_dashboards:sources`); verliert sie die
  Lease, hält sie die Schleife an. Auf Cores ohne Leases startet jede Instanz die Schleife selbst.
- „Jetzt abrufen“ und Speichern führt die Instanz aus, die die Anfrage bekommt. Der Git-Checkout liegt im
  gemeinsamen Speicher (`GIT_STORAGE_DIR`), alle Instanzen arbeiten also im selben Verzeichnis. Deshalb läuft jede
  Arbeit an einer Quelle – Abruf, Speichern, Löschen, Schreibprüfung – unter einer Sperre in der gemeinsamen
  Datenbank (`edash_src:<name>`): immer nur eine Instanz zur Zeit. Wartet eine Instanz länger als 30 Sekunden auf
  die andere, antwortet sie mit `503 source_busy`; der regelmäßige Abruf versucht es beim nächsten Durchlauf
  wieder. Bei gleichzeitigen Bearbeitungen desselben Dokuments bekommt einer einen Konflikt — nie ein stilles
  Überschreiben.
- Nach jeder Änderung sendet die Instanz `extended_dashboards:documents_changed` (Cluster-weit; Inhalt:
  `{source, version}`), und jede Instanz baut ihren Katalog aus der Datenbank neu auf.
- **`path`-Quellen brauchen geteilten Speicher**, wenn mehrere Instanzen laufen: Der erlaubte Ordner muss auf jeder
  Instanz derselbe sein, sonst sehen Instanzen verschiedene Dateien. Das gilt auch für die Schleife, die auf
  wechselnden Instanzen läuft.

## Was ein Benutzer mit `config:manage` damit anstoßen kann

- Den Core zu einem Abruf von **beliebigen `https`- oder `ssh`-Adressen** veranlassen, die der Core erreicht (auch
  im internen Netz); die Antwort kommt nur als Dokumente oder Fehlermeldung zurück.
- Den Core YAML-Dateien aus den erlaubten Wurzelordnern und aus Git-Checkouts lesen lassen und — bei
  beschreibbaren Quellen — YAML-Dateien dort anlegen, ersetzen oder löschen. Nichts außerhalb der Wurzelordner,
  keine Links, keine anderen Dateitypen.
- Gespeicherte Zugangsdaten **verwenden** (für die Quelle, zu der sie gehören), nicht auslesen.
