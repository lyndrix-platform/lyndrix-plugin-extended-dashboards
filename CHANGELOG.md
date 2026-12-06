# Changelog

Alle nennenswerten Änderungen an diesem Plugin. Das Format folgt
[Keep a Changelog](https://keepachangelog.com/de/1.1.0/); die Version entspricht der `version` im Manifest.

## [Unreleased]

### Hinzugefügt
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

## [0.1.0] - 2026-12-06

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
