"""/api/host-links (site admin: let someone else start a league here) and /api/host-invites (redeeming one)."""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, StrictInt

from ..auth import service as auth
from ..auth.deps import current_user
from ..auth.router import _me, _set_cookie
from ..db import get_db, transaction
from ..site import service as site
from . import service

router = APIRouter(prefix="/api", tags=["hosting"])


class LinkBody(BaseModel):
    days: StrictInt = 14
    note: str | None = Field(None, max_length=80)


class TokenBody(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class RegisterBody(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    email: str
    display_name: str
    password: str


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (service.HostError, site.SiteError, auth.AuthError) as e:
        raise HTTPException(e.status, str(e))


@router.get("/host-links")
def links(user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return _guard(service.list_links, conn, user["id"])


@router.post("/host-links", status_code=201)
def make_link(body: LinkBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Site admin: a one-time link that lets someone start their own league on this install. The token is shown once."""
    with transaction(conn):
        return _guard(service.create_link, conn, user["id"], body.days, body.note)


@router.delete("/host-links/{link_id}", status_code=204)
def revoke(link_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    with transaction(conn):
        _guard(service.revoke_link, conn, user["id"], link_id)


@router.get("/host-invites/{token}")
def preview(token: str, conn: sqlite3.Connection = Depends(get_db)):
    """Public, for a live link only: the install's name."""
    return _guard(service.preview, conn, token)


@router.post("/host-invites/accept")
def accept(body: TokenBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """An existing account redeems a host link."""
    with transaction(conn):
        _guard(service.redeem, conn, user["id"], body.token)
    return _me(conn, user)


@router.post("/host-invites/register", status_code=201)
def register(body: RegisterBody, request: Request, response: Response, conn: sqlite3.Connection = Depends(get_db)):
    """Sign up and redeem a host link in one step; signs the new account in."""
    _guard(service.preview, conn, body.token)                       # fail fast, before hashing a password
    with transaction(conn):
        user_id = _guard(auth.create_user, conn, body.email, body.display_name, body.password)
        _guard(service.redeem, conn, user_id, body.token)
        token = auth.create_session(conn, user_id, request.app.state.settings.session_days)
    user = auth.user_for_token(conn, token)
    if request.headers.get("x-gridiron-app"):
        return {**_me(conn, user), "token": token}
    _set_cookie(request, response, token)
    return _me(conn, user)
