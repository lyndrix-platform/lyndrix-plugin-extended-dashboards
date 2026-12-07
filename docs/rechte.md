# Rechte je Dashboard

Wer ein Dashboard sehen und wer darauf schalten darf, steht im Dashboard selbst (`access` auf Dashboard- und
Ansichtsebene) und in den Rechten, die der Core für dieses Plugin kennt. Die Gruppen und wer welche Rolle bekommt,
bleiben in der Benutzerverwaltung des Cores.

Alle Rechte des Plugins heißen im Core `plugin:lyndrix.plugin.extended_dashboards:<id>`. Unten steht nur `<id>`.

## Die Regeln

1. **Eintrittskarte.** Ohne `api:read` des Plugins (Rolle „Dashboards Viewer“, „Wall Tablet“ oder
   „Dashboards Administrator“) sieht man kein Dashboard, egal welche anderen Rechte man hat. Rechte je Dashboard
   schränken nur weiter ein. Eine Rolle aus `access.yaml` kann `api:read` nicht vergeben (das verbietet der Core);
   ein Benutzer braucht also die Viewer-Rolle **und** die Dashboard-Rollen.
2. **Dashboard sehen.** Ohne `access.view` sieht es jeder mit Eintrittskarte. Mit `access.view` nur, wer dieses
   Recht hat – oder `config:manage` (wer Dashboards bearbeitet, muss sie auch öffnen können).
3. **Ansicht sehen.** Das Dashboard ist sichtbar und die Ansicht hat kein eigenes `access.view`, oder man hat es,
   oder man hat `config:manage`. Ein Dashboard, dessen Ansichten alle verborgen sind, gilt als unsichtbar.
   **Unsichtbar heißt: nicht vorhanden.** Es fehlt in jeder Liste, die Adresse liefert 404 (nicht 403), seine
   Entities stehen in keiner Menge, die Ansicht fehlt im Dokument für den Browser.
4. **In einer Ansicht schalten.** Die Ansicht ist sichtbar und man hat das Steuerrecht. Das ist das
   `access.control` der Ansicht; fehlt es, das `access.control` des Dashboards; fehlt auch das, `api:write` des
   Plugins. Ein `access.control` der Ansicht **ersetzt** das des Dashboards, es kommt nicht dazu.
   `config:manage` erlaubt **kein** Schalten.
5. **Eine Entity schalten.** Die Karte erlaubt es laut Schema (`x-entity.control`) und man darf in mindestens
   einer der Ansichten schalten, in denen sie schaltbar vorkommt. `actions`, `readonly` und `confirm` gelten
   dashboardweit in der strengsten Fassung, für jeden gleich – auch wenn die strengere Stelle in einer Ansicht
   steht, die man nicht sieht. Die Fehlermeldung sagt nie, woher die Einschränkung kommt.
6. **Features** (`night`, `safety`, `away`, `guests`): Ihre Entities darf jeder lesen, der das Dashboard sieht –
   auch wenn dieselbe Entity sonst nur in einer verborgenen Ansicht vorkommt. Über Features wird nie eine Entity
   geschaltet. Eine Feature-Aktion auslösen (die Abwesenheitsfolge) darf, wer auf Dashboard-Ebene schalten darf:
   `access.control` des Dashboards, sonst `api:write`.
7. **Persönliche Zugänge.** `connectors: {ha: {account: personal}}` verlangt für diesen Konnektor den eigenen
   Zugang des Benutzers.
8. **Im Zweifel nein.** Unbekannte IDs, fehlerhafte Dokumente und eine Rechteprüfung, die selbst scheitert,
   ergeben „kein Recht“.

Karten, auf denen man nicht schalten darf, kommen im Browser als `readonly` an, damit die Oberfläche keine Knöpfe
anbietet, die der Server ablehnt. Der Server prüft trotzdem jede Aktion selbst.

API-Schlüssel mit eingeschränkten Scopes und der System-Schlüssel verhalten sich wie im Core festgelegt: Ein
Schlüssel braucht das Recht in seinen Scopes; der System-Schlüssel und Superadmins dürfen alles.

### Beispiel

```yaml
# dashboards/technik.yaml
id: technik
title: Technik
access:
  view: dash.technik.view
  control: dash.technik.control
views:
  - id: main
    title: Übersicht
    cards: [...]
  - id: admin
    title: Admin
    access: { view: dash.technik.admin }
    cards: [...]
```

```yaml
# access.yaml
permissions:
  - { id: dash.technik.view, label: Technik ansehen }
  - { id: dash.technik.control, label: Technik schalten }
  - { id: dash.technik.admin, label: Technik – Admin-Ansicht }
roles:
  - id: technik
    label: Technik
    permissions: [dash.technik.view, dash.technik.control]
  - id: technik-admin
    label: Technik (Admin)
    permissions: [dash.technik.view, dash.technik.control, dash.technik.admin]
    auto_map_groups: [Technik-Admins]
```

| Benutzer hat | sieht | schaltet in |
|---|---|---|
| Viewer-Rolle | nichts von `technik` | – |
| Viewer + `technik` | Übersicht | Übersicht |
| Viewer + `technik-admin` | Übersicht, Admin | Übersicht, Admin |
| Viewer + nur `dash.technik.view` | Übersicht | nichts |
| Administrator-Rolle (`config:manage`, `api:write`) | Übersicht, Admin | nichts, weil `access.control` gesetzt ist und `api:write` dann nicht zählt |

## Was beim Core angemeldet wird

Der Host meldet bei jedem Start und nach jeder Änderung einer Quelle Rechte und Rollen beim Core an (ab Core
1.13). Angemeldet wird:

- jedes Recht aus einer `access.yaml`;
- **jedes Recht, das ein Dashboard benutzt, aber keine `access.yaml` erklärt.** Es bekommt einen erzeugten Namen
  aus Dashboard-Titel und „ansehen“ bzw. „schalten“ (bei einer Ansicht: „Technik – Admin ansehen“). Wer nur
  `access: {view: dash.technik.view}` schreibt, kann das Recht also sofort in der Benutzerverwaltung vergeben.
  Der Editor zeigt das als Hinweis;
- jede Rolle aus einer `access.yaml`.

Regeln dabei:

- **Reihenfolge der Quellen entscheidet.** Erklären zwei Quellen dasselbe Recht oder dieselbe Rolle, gilt die
  erste; die zweite wird als Problem gemeldet und nie zusammengeführt. Das gilt auch, wenn die erste Erklärung
  fehlerhaft ist – dann wird das Recht gar nicht angemeldet.
- **Eine Rolle vergibt nur Rechte ihrer eigenen Quelle.** Listet sie ein Recht, das eine andere Quelle erklärt hat
  (oder das fehlerhaft war), fällt es aus der Rolle heraus; die Rolle selbst bleibt.
- **Reserviert** sind die IDs der Rechte und Rollen aus dem Manifest des Plugins (Rollen `admin`, `tablet`,
  `viewer`). Eine `access.yaml`, die sie erklärt, wird mit einem Problem übergangen.
- IDs wie `api.read` sind erlaubt, haben aber **keine** besondere Bedeutung: `api.read` ist nicht das Leserecht
  `api:read` des Plugins.
- **Grenzen des Cores** (200 Rechte, 50 Rollen, 10 Gruppen je Rolle, Namen bis 100 Zeichen, Beschreibung bis 500,
  keine Steuerzeichen) prüft der Host vorher. Was darüber liegt, fällt einzeln und immer gleich heraus (zuerst
  erklärte Rechte, dann die automatisch angelegten), mit einem Problem. Eine einzelne fehlerhafte Zeile kann so
  nie die ganze Anmeldung scheitern lassen.
- Ohne Änderung bleibt die angemeldete Liste genau gleich; der Host meldet dann nicht neu an.

Auf einem Core vor 1.13 wird nichts angemeldet. Ein Dashboard mit `access.view` sehen dann nur Benutzer mit
`config:manage` (sowie Superadmins, der System-Schlüssel und wer das Recht schon direkt in einer Gruppe stehen hat).

### Automatische Gruppenzuordnung (`auto_map_groups`)

| Quelle | `auto_map_groups` wirkt |
|---|---|
| `db` (in der Oberfläche gepflegt) | ja |
| `git`, `path` | nur wenn ein Admin es für diese Quelle ausdrücklich erlaubt hat; Standard: nein |

Erlaubt wird es mit `"allow_group_mapping": true` in der Konfiguration der Quelle (`POST /sources`,
`PUT /sources/{name}`). Für `db` ist es immer an und lässt sich nicht abschalten.

Wirkt es nicht, wird die Rolle ohne Zuordnung angemeldet und ein Problem gemeldet. Grund: Wer in ein Git-Repo
pushen kann, soll nicht selbst bestimmen, welche Gruppen eine Rolle bekommen. Der Core ordnet eine Rolle einer
Gruppe nur **einmal** zu; entfernt ein Admin sie danach, bleibt sie entfernt.

## Umbenennen und Löschen

Verschwindet ein Recht (Dashboard gelöscht, ID umbenannt), meldet der Host es nicht mehr an und der Core führt es
nicht mehr. **Gruppen und Benutzer, denen das Recht oder eine Rolle damit direkt zugewiesen war, behalten den
Eintrag** – er ist nur nicht mehr sichtbar und wirkt nicht, solange nichts die ID benutzt.

Folgen für den Betrieb:

- **Eine alte ID wird wieder lebendig, sobald sie wieder benutzt wird.** Schreibt jemand später
  `access: {view: dash.alt.view}` in ein neues Dashboard, sehen es alle, die `dash.alt.view` noch aus früheren
  Zeiten in ihrer Gruppe haben – auch wenn das Recht inzwischen gar nicht mehr angemeldet war. Der Core prüft nur,
  ob jemand die ID hat, nicht, ob sie angemeldet ist. Dasselbe gilt für Rollen-IDs: Eine wieder angemeldete Rolle
  gilt sofort für alle Gruppen, die sie noch tragen.
- Deshalb: **IDs nicht wiederverwenden.** Für ein neues Dashboard eine neue ID wählen; beim Umbenennen die alte ID
  in der Benutzerverwaltung aus den Gruppen entfernen.
- Rechte, die nur über eine Rolle aus `access.yaml` kamen, sind sofort weg, wenn die Rolle sie nicht mehr enthält.

## Für Entwickler

Alles liegt in `app/logic/access/` und hängt nicht an Service, Router oder Oberfläche.

| Aufgabe | Aufruf |
|---|---|
| Rechte eines Aufrufers für ein Dashboard | `decide(model, identity.allows) -> Grant` |
| Liste der sichtbaren Dashboards | `visible_dashboards(models, identity.allows) -> list[dict]` |
| Routen absichern | `require_visible`, `require_view`, `require_entity`, `require_control`, `require_feature_control` (werfen `AccessDenied` mit `status` 404/403 und `code`) |
| Anmeldung planen | `build_plan(quellen, dashboards, reserved_permissions=…, reserved_roles=…) -> RegistrationPlan` |
| Reservierte IDs | `reserved_from_manifest(manifest)` |
| Anmelden | `Registrar().apply(ctx, plan)` (überspringt unveränderte Pläne) oder `apply(ctx, plan, previous=…)` |

Fehlercodes der Routen: `dashboard_not_found`, `view_not_found`, `entity_not_found` (404); `not_controllable`,
`control_forbidden`, `readonly`, `action_not_allowed`, `feature_control_forbidden` (403).

Anmeldereihenfolge: erst die Rollen, beschränkt auf Rechte, die vorher und nachher angemeldet sind; dann die
Rechte; dann die Rollen vollständig. So listet eine Rolle nie ein Recht, das gerade nicht angemeldet ist. Scheitert
ein Schritt, bleibt höchstens eine Teilmenge der neuen Rollen stehen (scheitert schon der erste, werden die Rollen
geleert) – nie mehr Rechte als gewollt.
