"""FastAPI application: `uvicorn app.main:app`."""

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routers import auth, autopilot, campaigns, clips, growth, sources, system
from app.config import get_settings
from app.security import require_admin

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

@asynccontextmanager
async def lifespan(_app):
    _startup()
    yield


app = FastAPI(title="Clipper Studio API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_origins, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])

protected = [Depends(require_admin)]
app.include_router(system.public)
app.include_router(auth.router)
app.include_router(system.router, dependencies=protected)
app.include_router(campaigns.router, dependencies=protected)
app.include_router(sources.router, dependencies=protected)
app.include_router(clips.router, dependencies=protected)
app.include_router(growth.router, dependencies=protected)
app.include_router(autopilot.router, dependencies=protected)


def _startup() -> None:
    import app.jobs.handlers  # noqa: F401  (handler registry; also used for synchronous checks)
    from app.db import session_scope
    from app.jobs.handlers import ensure_global_terms

    try:
        with session_scope() as db:
            ensure_global_terms(db)
    except Exception as e:  # database not migrated yet
        logging.getLogger("clipper").warning("startup seed skipped: %s", e)
