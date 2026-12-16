"""FastAPI application: `uvicorn app.main:app`."""

import logging

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routers import campaigns, clips, sources, system
from app.config import get_settings
from app.security import require_admin

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(title="Clipper Studio API", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_origins, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])

protected = [Depends(require_admin)]
app.include_router(system.public)
app.include_router(system.router, dependencies=protected)
app.include_router(campaigns.router, dependencies=protected)
app.include_router(sources.router, dependencies=protected)
app.include_router(clips.router, dependencies=protected)


@app.on_event("startup")
def _startup() -> None:
    import app.jobs.handlers  # noqa: F401  (handler registry; also used for synchronous checks)
    from app.db import session_scope
    from app.jobs.handlers import ensure_global_terms

    try:
        with session_scope() as db:
            ensure_global_terms(db)
    except Exception as e:  # database not migrated yet
        logging.getLogger("clipper").warning("startup seed skipped: %s", e)
