# Fitness Sync Tool

Lokales Tool zum Synchronisieren von Trainingseinheiten zwischen Fitness-Plattformen
(z.B. alte Polar-Flow-Historie nach Garmin Connect übernehmen), gebaut auf einem
generischen Provider-Framework, das sich um weitere Plattformen erweitern lässt.

Details zur Architektur: siehe `providers/base.py`, `core/sync_engine.py`.

## Setup

```
uv sync
uv run alembic upgrade head
uv run sync-tool
```

Die App läuft dann unter http://127.0.0.1:8000 — dort direkt das Dashboard.

## Ablauf: Polar-Historie nach Garmin migrieren

1. **Vollständigen Polar-Export anfordern** (GDPR-Export in den Polar-Flow-Kontoeinstellungen)
   — das kann Stunden bis Tage dauern, also früh anstoßen. Alternativ einzelne
   Sessions manuell als TCX/GPX aus Polar Flow exportieren.
2. Im Dashboard unter **1. Polar Flow** den Pfad zum Export-Ordner oder zur
   `.zip`-Datei angeben und verbinden.
3. Im Dashboard unter **2. Garmin Connect** E-Mail/Passwort angeben und verbinden.
   Falls Garmin einen Bestätigungscode verlangt, wird automatisch zur MFA-Eingabe
   weitergeleitet.
4. Sobald beide Karten "Verbunden" zeigen, unter **3. Übertragen** auf
   "Historie von Polar zu Garmin übertragen" klicken — das war's.
5. Ersten Lauf mit einem Export-Unterordner testen, der nur wenige Sessions enthält,
   bevor die komplette Historie synchronisiert wird (Garmin kann bei zu vielen
   Uploads in kurzer Zeit blocken).

Die getrennten Seiten **Verbindungen** (`/connections`) und **Neuer Sync**
(`/sync/new`) existieren weiterhin für Sonderfälle (z.B. eine Verbindung löschen,
oder einen Sync mit eingeschränktem Datumsbereich starten).

**Hinweis:** Es gibt nur die Richtung Polar → Garmin. Garmin → Polar lässt sich
nicht automatisieren, da Polar keine Schnittstelle für Drittanbieter zum
Hochladen von Trainingseinheiten anbietet (nur manuelle Einzeleinträge über die
Polar-Flow-Weboberfläche) — siehe `CLAUDE.md` für Details.

## Tests

```
uv run pytest
```
