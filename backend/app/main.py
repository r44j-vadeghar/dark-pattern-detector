from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import db
from .deps import Conn
from .routes import feedback, models, scans

log = logging.getLogger("dark_patterns")
REPO_ROOT = Path(__file__).resolve().parents[2]


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    db.init_db()
    if os.environ.get("ADMIN_TOKEN") is None:
        log.warning("ADMIN_TOKEN is not set; using the development token")
    yield


app = FastAPI(
    title="Dark Pattern Detector API",
    version="0.1.0",
    description="Receives scans from the Chrome extension, stores feedback, and runs the "
    "review, dataset and model-version loop.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^chrome-extension://[a-p]{32}$",
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Admin-Token"],
)
app.include_router(scans.router)
app.include_router(feedback.router)
app.include_router(models.router)


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse("/admin/")


@app.get("/api/health", tags=["meta"])
def health(conn: Conn) -> dict[str, Any]:
    model = db.active_model(conn)
    return {"ok": True, "model_version": model["version"]}


app.mount("/admin", StaticFiles(directory=REPO_ROOT / "admin", html=True), name="admin")
