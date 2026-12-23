"""/api/notifications: the signed-in person's notifications (the bell in the site header)."""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, StrictBool, StrictInt

from ..auth.deps import current_user
from ..db import get_db
from . import service

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


class ReadBody(BaseModel):
    ids: list[StrictInt] = []
    all: StrictBool = False


@router.get("/summary")
def get_summary(user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Unread count and newest id: cheap enough to poll every few seconds."""
    return service.summary(conn, user["id"])


@router.get("")
def get_notifications(limit: int = Query(service.LIST_LIMIT, ge=1, le=200), after: int = Query(0, ge=0), user=Depends(current_user),
                      conn: sqlite3.Connection = Depends(get_db)):
    return service.listing(conn, user["id"], limit, after)


@router.post("/read")
def read(body: ReadBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return service.mark_read(conn, user["id"], None if body.all else body.ids[:500])
