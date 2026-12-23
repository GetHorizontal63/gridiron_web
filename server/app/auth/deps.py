"""FastAPI dependencies for authentication."""

from __future__ import annotations

import sqlite3

from fastapi import Depends, HTTPException, Request

from ..db import get_db
from .service import COOKIE_NAME, user_for_token


def bearer(request: Request) -> str | None:
    """The app's session token (Authorization: Bearer ...); browsers use the cookie instead."""
    h = request.headers.get("authorization") or ""
    return h[7:].strip() or None if h[:7].lower() == "bearer " else None


def optional_user(request: Request, conn: sqlite3.Connection = Depends(get_db)):
    return user_for_token(conn, bearer(request) or request.cookies.get(COOKIE_NAME))


def current_user(user=Depends(optional_user)):
    if user is None:
        raise HTTPException(401, "not logged in")
    return user
