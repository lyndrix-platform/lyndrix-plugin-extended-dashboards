# Changelog

Alle nennenswerten Änderungen an diesem Plugin. Das Format folgt
[Keep a Changelog](https://keepachangelog.com/de/1.1.0/); die Version entspricht der `version` im Manifest.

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
