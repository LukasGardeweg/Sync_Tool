# Fitness Sync Tool

Lokale, selbst gehostete App zum Übertragen von Trainingseinheiten zwischen
Fitness-Plattformen. Konkreter Anwendungsfall: die komplette alte
Trainingshistorie aus Polar Flow nach Garmin Connect übernehmen. Die
Architektur ist bewusst generisch (Provider-Framework), damit sich bei Bedarf
weitere Plattformen ergänzen lassen — aktuell sind aber nur Polar (als Quelle)
und Garmin (als Ziel) angebunden, und die Web-Oberfläche ist gezielt auf genau
diesen einen Anwendungsfall zugeschnitten (Dashboard, siehe unten).

## Wichtige Einschränkung: nur Polar → Garmin

Es gibt **keine** Richtung Garmin → Polar, und das ist kein fehlendes Feature,
sondern eine bewusste Entscheidung: Polar bietet keine bekannte Schnittstelle
(offiziell oder inoffiziell), über die Drittanbieter-Apps Trainingseinheiten
in ein Nutzerkonto hochladen könnten — nur manuelle Einzeleinträge über die
Polar-Flow-Weboberfläche. `PolarFileImportProvider.capabilities.can_upload`
ist deshalb `False`; das Framework verhindert diese Richtung dadurch bereits
strukturell. **Nicht versuchen, das als "Bug" zu fixen.**

Ebenso liefert Polars offizielle API (AccessLink) nur die letzten ~90 Tage
Historie — deshalb gibt es bewusst **keinen** Polar-Login/OAuth in dieser App,
nur den Datei-Import (siehe `providers/polar_file_import.py`).

## Verzeichnisstruktur

```
Sync_Tool/
  pyproject.toml / uv.lock        uv-basiertes Python-Projekt
  alembic.ini, alembic/           DB-Migrationen (siehe unten)
  README.md                        Setup- und Nutzungsanleitung für Menschen
  data/                             gitignored, zur Laufzeit erzeugt: app.db, .secret.key, cache/

  src/sync_tool/
    __init__.py                    main() – Einstiegspunkt für `uv run sync-tool` (startet uvicorn)

    core/                          Provider-unabhängiger Sync-Kern
      models.py                     NormalizedSession – die "gemeinsame Sprache" zwischen allen Providern
      sport_types.py                 normalize_sport_type() – mappt providerspezifische Sportarten auf ein gemeinsames Vokabular
      dedup.py                        compute_dedup_key(), find_exact_match(), find_fuzzy_matches()
      sync_engine.py                   run_sync() – orchestriert einen kompletten Sync-Lauf; iter_source_sessions() liest von der Quelle (inkl. Pfad-Fallback aus der Connection-Config)

    providers/                     Anbindung einzelner Plattformen ans generische Interface
      base.py                       Provider-Protocol, ProviderCapabilities, WorkoutRef, BaseProvider
      registry.py                     PROVIDERS-Dict, @register_provider("key"), get_provider()
      exceptions.py                    NotSupportedByProvider, AuthenticationError, AuthExpiredError, MfaRequiredError
      polar_file_import.py             PolarFileImportProvider – parst TCX/GPX/FIT aus Ordner/ZIP (Polar-GDPR-Export)
      garmin.py                        GarminProvider – Login (inkl. MFA-Flow) + Upload via `garminconnect`/`garth`

    storage/                       Persistenz
      paths.py                       DATA_DIR/DB_PATH (überschreibbar via Env-Var SYNC_TOOL_DATA_DIR, u.a. für Tests)
      crypto.py                       Fernet-Verschlüsselung für Connection-Configs (Zugangsdaten/Tokens), Key liegt in data/.secret.key
      db.py                            SQLAlchemy Engine/Session, init_db(), session_scope(), get_db() (FastAPI-Dependency)
      models.py                        ORM: ProviderConnection, SyncRun, SyncLedgerEntry (Dedup), SyncLogEntry

    web/                           FastAPI-Oberfläche (Jinja2 + htmx, kein SPA-Build)
      app.py                          FastAPI-App, bindet Router ein, ruft init_db() beim Start
      templates.py                     Jinja2Templates-Instanz
      routers/
        dashboard.py                    GET / (Startseite), POST /dashboard/sync – der Ein-Klick-Flow
        connections.py                   GET/POST /connections, MFA-Unterseiten, Löschen
        sync.py                           start_sync_run() (gemeinsame Hilfsfunktion), /sync/new, /sync/{id} (Status/Log), /sync/history
      templates/                        dashboard.html + Formularseiten + _partials/ (htmx-Fragmente wie der Log-Tail)
      static/htmx.min.js               lokal vendored, keine CDN-Abhängigkeit

  tests/
    conftest.py                    setzt SYNC_TOOL_DATA_DIR auf ein Temp-Verzeichnis, db_session-Fixture (In-Memory-SQLite)
    test_dedup.py                  Dedup-Key-Bucketing und Fuzzy-Match-Logik
    test_polar_file_import.py      TCX/GPX/FIT-Parsing, ZIP-Import, defensives Überspringen kaputter Dateien
    test_sync_engine.py            Sync-Lauf-Orchestrierung inkl. Re-Run-Dedup, Fehlerpfade, Pfad-Fallback (Fake-Provider, kein echtes Netzwerk)
    test_dashboard.py              End-to-End über TestClient + echte (Temp-)SQLite-DB, Polar/Garmin per Provider-Registry gegen Fakes getauscht
    fixtures/                      Beispiel-TCX/GPX für die Parser-Tests
```

## Wie ein Sync-Lauf abläuft

1. Nutzer klickt auf dem Dashboard (`web/routers/dashboard.py`, `POST /dashboard/sync`) auf
   "Historie übertragen" (oder nutzt das fortgeschrittenere `POST /sync/new`-Formular).
2. `start_sync_run()` (`web/routers/sync.py`) legt eine `SyncRun`-Zeile an (Status `pending`)
   und plant den eigentlichen Lauf als FastAPI-`BackgroundTask` ein.
3. Der Background-Task (`_run_sync_background`) öffnet eine eigene DB-Session
   (`storage.db.session_scope()` – *nicht* die Request-Session, da der Task nach der
   Response weiterläuft) und ruft `core.sync_engine.run_sync()` auf.
4. `run_sync()` holt die passenden Provider über `providers.registry.get_provider()`,
   liest per `iter_source_sessions()` alle `NormalizedSession`s von der Quelle
   (bei Datei-Import-Providern ggf. mit Pfad-Fallback aus der gespeicherten
   Connection-Config, falls kein expliziter Pfad übergeben wurde).
5. Für jede Session prüft `core/dedup.py`, ob sie (per gebuckettem `dedup_key`)
   schon an dieses Ziel übertragen wurde → überspringen; bei unklaren Fuzzy-Treffern
   → als `needs_review` markieren statt automatisch zu entscheiden; sonst hochladen
   und das Ergebnis (Erfolg/Fehler) in `SyncLedgerEntry` festhalten.
6. Jeder Schritt wird zusätzlich als `SyncLogEntry` geschrieben; die Status-Seite
   (`GET /sync/{run_id}`) pollt das per htmx (`_partials/log_tail.html`) alle 2s,
   bis der Lauf einen Endzustand (`success`/`partial`/`failed`) erreicht.

Ein Lauf ist **idempotent**: erneutes Starten mit denselben Quelldaten führt wegen
des Ledgers zu keinen doppelten Uploads.

## Provider-Modell: einen neuen Provider ergänzen

1. Neue Datei in `providers/`, Klasse erbt von `BaseProvider` (`providers/base.py`).
2. `key` (eindeutiger String) und `capabilities` (`ProviderCapabilities(...)`) setzen –
   nur die tatsächlich unterstützten Flags auf `True` (`can_list`, `can_download`,
   `can_upload`, `can_import_files`, `requires_auth`).
3. Nur die Methoden überschreiben, die zu den eigenen Capabilities passen
   (`authenticate`, `list_sessions`, `download_session`, `upload_session`,
   `import_from_path`) – alles andere wirft über `BaseProvider` automatisch
   `NotSupportedByProvider`.
4. Klasse mit `@register_provider("mein_key")` dekorieren.
5. Modul in `providers/__init__.py` importieren (sonst registriert sich der
   Provider nie, da der Decorator sonst nie ausgeführt wird).
6. Falls der Provider im Dashboard/Connections-Formular Eingabefelder braucht:
   `PROVIDER_LABELS` / `PROVIDER_FORM_FIELDS` in `web/routers/connections.py` ergänzen.

Der Sync-Kern (`core/`) muss dafür **nicht** angefasst werden – das ist der ganze
Sinn des Capability-Modells.

## Befehle

```
uv sync                      # Dependencies installieren / venv aufbauen
uv run alembic upgrade head  # DB-Schema anlegen/aktualisieren
uv run sync-tool             # App starten (http://127.0.0.1:8000)
uv run pytest                # Tests laufen lassen
```

## Bekannter Windows/uv-Stolperstein

`uv run …` kann gelegentlich mit `failed to remove file '.venv/lib64': Zugriff
verweigert` fehlschlagen (Windows-Symlink-Rechte). Fix: `.venv`-Ordner löschen
und `uv sync` neu laufen lassen. Falls das wiederholt auftritt, hilft dauerhaft
das Aktivieren des Windows-Entwicklermodus (Einstellungen → Für Entwickler),
da Windows sonst Symlink-Operationen ohne Admin-Rechte blockiert.
