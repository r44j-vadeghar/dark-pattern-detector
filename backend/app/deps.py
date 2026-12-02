from __future__ import annotations

import hmac
import os
from typing import Annotated, Any

from fastapi import Depends, Header, HTTPException, status

from . import db

DEFAULT_ADMIN_TOKEN = "dev-admin-token"

Conn = Annotated[db.Connection, Depends(db.get_connection)]


def admin_token() -> str:
    return os.environ.get("ADMIN_TOKEN", DEFAULT_ADMIN_TOKEN)


def require_admin(x_admin_token: Annotated[str | None, Header()] = None) -> None:
    supplied = x_admin_token or ""
    if not hmac.compare_digest(supplied.encode(), admin_token().encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Admin token missing or wrong")


Admin = Annotated[None, Depends(require_admin)]


def host_of(url: Any) -> str:
    return str(url.host or "").lower()
