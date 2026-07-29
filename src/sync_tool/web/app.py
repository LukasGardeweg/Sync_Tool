from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

import sync_tool.providers  # noqa: F401  (registers built-in providers as a side effect)
from sync_tool.storage.db import init_db
from sync_tool.web.routers import connections, dashboard, sync

app = FastAPI(title="Fitness Sync Tool")

app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")
app.include_router(dashboard.router)
app.include_router(connections.router)
app.include_router(sync.router)


@app.on_event("startup")
def on_startup() -> None:
    init_db()
