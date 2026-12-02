from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .detector import Example, LabelledText, evaluate, normalize

APP_DIR = Path(__file__).resolve().parent
DEFAULT_DATABASE_URL = "postgresql://localhost:5432/dark_patterns"

Connection = psycopg.Connection[dict[str, Any]]


def database_url() -> str:
    return os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)


def connect() -> Connection:
    return psycopg.connect(database_url(), row_factory=dict_row)


def get_connection() -> Iterator[Connection]:
    with connect() as conn:
        yield conn


def init_db() -> None:
    with connect() as conn:
        conn.execute((APP_DIR / "schema.sql").read_text())
        seed_test_set(conn)
        if conn.execute("select 1 from model_versions limit 1").fetchone() is None:
            build_model_version(conn, notes="Hand-written rules only, no learned examples")


def seed_test_set(conn: Connection) -> None:
    items = json.loads((APP_DIR / "test_set.json").read_text())
    with conn.cursor() as cur:
        for item in items:
            cur.execute(
                """
                insert into dataset_items (text, normalized, label, split, source)
                values (%s, %s, %s, 'test', 'seed')
                on conflict (split, normalized, label) do nothing
                """,
                (item["text"], normalize(item["text"]), item["label"]),
            )


def train_examples(conn: Connection, max_item_id: int) -> list[Example]:
    rows = conn.execute(
        """
        select id, text, normalized, label from dataset_items
        where split = 'train' and id <= %s order by id
        """,
        (max_item_id,),
    ).fetchall()
    return [Example(row["id"], row["text"], row["normalized"], row["label"]) for row in rows]


def test_items(conn: Connection) -> list[LabelledText]:
    rows = conn.execute(
        "select text, label from dataset_items where split = 'test' order by id"
    ).fetchall()
    return [LabelledText(row["text"], row["label"]) for row in rows]


def active_model(conn: Connection) -> dict[str, Any]:
    row = conn.execute("select * from model_versions where is_active").fetchone()
    if row is None:
        raise RuntimeError("No active model version")
    return row


def active_examples(conn: Connection) -> tuple[int, list[Example]]:
    model = active_model(conn)
    return model["version"], train_examples(conn, model["max_train_item_id"])


def build_model_version(conn: Connection, notes: str | None = None) -> dict[str, Any]:
    max_id_row = conn.execute(
        "select coalesce(max(id), 0) as max_id from dataset_items where split = 'train'"
    ).fetchone()
    max_item_id = max_id_row["max_id"] if max_id_row else 0
    examples = train_examples(conn, max_item_id)
    metrics = evaluate(test_items(conn), examples)
    if notes is None and examples:
        notes = f"Rules plus {len(examples)} approved example{'s' if len(examples) != 1 else ''}"
    version_row = conn.execute(
        "select coalesce(max(version), 0) + 1 as next from model_versions"
    ).fetchone()
    version = version_row["next"] if version_row else 1
    conn.execute("update model_versions set is_active = false where is_active")
    row = conn.execute(
        """
        insert into model_versions
          (version, max_train_item_id, train_size, metrics, is_active, notes)
        values (%s, %s, %s, %s, true, %s)
        returning *
        """,
        (version, max_item_id, len(examples), Jsonb(metrics), notes),
    ).fetchone()
    if row is None:
        raise RuntimeError("Model version was not saved")
    return row
