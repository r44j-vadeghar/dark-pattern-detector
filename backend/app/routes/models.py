from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from .. import db
from ..deps import Admin, Conn
from ..schemas import RebuildIn

router = APIRouter(prefix="/api")


@router.get("/dataset", tags=["dataset"])
def list_dataset(conn: Conn, _: Admin, split: str | None = None) -> list[dict[str, Any]]:
    return conn.execute(
        """
        select id, text, label, split, source, feedback_id, created_at from dataset_items
        where %(split)s::text is null or split = %(split)s
        order by split, id
        """,
        {"split": split},
    ).fetchall()


@router.get("/models", tags=["models"])
def list_models(conn: Conn) -> list[dict[str, Any]]:
    return conn.execute("select * from model_versions order by version desc").fetchall()


@router.post("/models/rebuild", tags=["models"])
def rebuild_model(body: RebuildIn, conn: Conn, _: Admin) -> dict[str, Any]:
    conn.execute("select pg_advisory_xact_lock(hashtext('model_versions'))")
    return db.build_model_version(conn, notes=body.notes)


@router.post("/models/{version}/activate", tags=["models"])
def activate_model(version: int, conn: Conn, _: Admin) -> dict[str, Any]:
    exists = conn.execute("select 1 from model_versions where version = %s", (version,)).fetchone()
    if exists is None:
        raise HTTPException(404, "Model version not found")
    conn.execute("update model_versions set is_active = false where is_active")
    conn.execute("update model_versions set is_active = true where version = %s", (version,))
    return db.active_model(conn)
