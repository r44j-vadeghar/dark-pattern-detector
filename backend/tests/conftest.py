from __future__ import annotations

import os
from collections.abc import Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://localhost:5432/dark_patterns_test"
)
ADMIN_TOKEN = "test-admin-token"


@pytest.fixture()
def client() -> Iterator[TestClient]:
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
    os.environ["ADMIN_TOKEN"] = ADMIN_TOKEN
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("drop schema public cascade")
        conn.execute("create schema public")
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def admin_headers() -> dict[str, str]:
    return {"X-Admin-Token": ADMIN_TOKEN}
