# Fitness Sync Tool

Local tool for syncing workouts between fitness platforms (e.g. migrating your
old Polar Flow history over to Garmin Connect), built on a generic provider
framework that can be extended to other platforms.

Architecture details: see `providers/base.py`, `core/sync_engine.py`.

## Setup

```
uv sync
uv run alembic upgrade head
uv run sync-tool
```

The app then runs at http://127.0.0.1:8000 — the dashboard is right there.

## Walkthrough: migrating Polar history to Garmin

1. **Request a full Polar export** (GDPR export in Polar Flow account settings)
   — this can take hours to days, so kick it off early. Alternatively, export
   individual sessions manually as TCX/GPX from Polar Flow.
2. On the dashboard, under **1. Polar Flow**, enter the path to the export
   folder or `.zip` file and connect.
3. Under **2. Garmin Connect**, enter your email/password and connect. If
   Garmin asks for a verification code, you'll be redirected to the MFA
   prompt automatically.
4. Once both cards show "Connected", click **"Transfer history from Polar to
   Garmin"** under **3. Transfer** — that's it.
5. Test the first run against an export subfolder with only a few sessions
   before syncing the full history (Garmin can start blocking uploads if too
   many happen in a short time).

   ![Dashboard](SYNC_TOOL/Screenshot_Interface.png)

The separate **Connections** (`/connections`) and **New Sync** (`/sync/new`)
pages still exist for edge cases (e.g. deleting a connection, or starting a
sync limited to a specific date range).

**Note:** Only the Polar → Garmin direction exists. Garmin → Polar can't be
automated, since Polar offers no third-party interface for uploading workouts
(only manual single entries via the Polar Flow web UI) — see `CLAUDE.md` for
details.

## Tests

```
uv run pytest
```

## Status

This project is still under active development. Right now it's scoped
tightly to the Polar → Garmin use case, and the Polar side currently focuses
specifically on importing Polar's JSON-based GDPR export
(`training-session_*.json`) rather than the full range of Polar's own export
formats. Planned next steps:

- Support for additional provider platforms beyond Polar and Garmin
- More flexible sync options (e.g. restricting a run to a specific date
  range, filtering by sport type)
