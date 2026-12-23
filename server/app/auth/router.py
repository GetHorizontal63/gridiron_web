"""/api/auth, /api/invites and password reset links"""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..db import get_db, transaction
from ..leagues import service as leagues
from ..security import DUMMY_HASH, verify_password
from . import resets, service
from ..site import service as site
from ..hosting import service as hosting
from .deps import current_user

router = APIRouter(prefix="/api", tags=["auth"])


class RegisterBody(BaseModel):
    invite_token: str = Field(min_length=10, max_length=200)
    email: str
    display_name: str
    password: str


class LoginBody(BaseModel):
    email: str
    password: str


class TokenBody(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class ResetBody(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    password: str


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _set_cookie(request: Request, response: Response, token: str) -> None:
    s = request.app.state.settings
    response.set_cookie(
        service.COOKIE_NAME,
        token,
        max_age=s.session_days * 86400,
        httponly=True,
        samesite="lax",
        secure=s.cookie_secure,
        path="/",
    )


def _me(conn: sqlite3.Connection, user) -> dict:
    return {
        "id": user["id"],
        "email": user["email"],
        "display_name": user["display_name"],
        "leagues": leagues.memberships(conn, user["id"]),
        "is_admin": site.is_admin(conn, user["id"]),
        "can_create_league": hosting.can_create_league(conn, user["id"]),
    }


@router.post("/auth/register", status_code=201)
def register(body: RegisterBody, request: Request, response: Response, conn: sqlite3.Connection = Depends(get_db)):
    """Create an account and claim the invite's team in one step."""
    s = request.app.state.settings
    try:
        leagues.preview_invite(conn, body.invite_token)  # fail fast, before hashing a password
        with transaction(conn):
            user_id = service.create_user(conn, body.email, body.display_name, body.password)
            claimed = leagues.claim_invite(conn, user_id, body.invite_token)
            token = service.create_session(conn, user_id, s.session_days)
    except (service.AuthError, leagues.LeagueError) as e:
        raise HTTPException(e.status, str(e))
    _set_cookie(request, response, token)
    user = service.user_for_token(conn, token)
    return {**_me(conn, user), "claimed": claimed}


@router.post("/auth/login")
def login(body: LoginBody, request: Request, response: Response, conn: sqlite3.Connection = Depends(get_db)):
    throttle = request.app.state.login_throttle
    email = body.email.strip().lower()
    keys = (f"ip:{_client_ip(request)}", f"acct:{email}")
    if any(throttle.blocked(k) for k in keys):
        raise HTTPException(429, "too many attempts; try again later")
    row = conn.execute("SELECT id, password_hash FROM users WHERE email = ?", (email,)).fetchone()
    ok = verify_password(body.password, row["password_hash"] if row else DUMMY_HASH)
    if not (row and ok):
        for k in keys:
            throttle.record(k)
        raise HTTPException(401, "incorrect email or password")
    throttle.clear(f"acct:{email}")
    token = service.create_session(conn, row["id"], request.app.state.settings.session_days)
    if request.headers.get("x-gridiron-app"):
        # the phone app keeps the session token itself and sends it as a bearer token (no cookie)
        return {**_me(conn, service.user_for_token(conn, token)), "token": token}
    _set_cookie(request, response, token)
    return _me(conn, service.user_for_token(conn, token))


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, conn: sqlite3.Connection = Depends(get_db)):
    from .deps import bearer
    service.delete_session(conn, bearer(request) or request.cookies.get(service.COOKIE_NAME))
    response.delete_cookie(service.COOKIE_NAME, path="/")


@router.get("/auth/me")
def me(user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return _me(conn, user)


@router.get("/invites/{token}")
def invite_preview(token: str, conn: sqlite3.Connection = Depends(get_db)):
    """What a person sees before registering. Reveals only league/team names, and only for a live token."""
    try:
        return leagues.preview_invite(conn, token)
    except leagues.LeagueError as e:
        raise HTTPException(e.status, str(e))


@router.post("/invites/accept")
def invite_accept(body: TokenBody, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """An existing account claims a team from an invite."""
    try:
        return leagues.accept_invite(conn, user["id"], body.token)
    except leagues.LeagueError as e:
        raise HTTPException(e.status, str(e))


# -- password resets ---------------------------------------------------------------------------------------------------------


@router.post("/leagues/{league_id}/teams/{team_id}/password-reset", status_code=201)
def make_reset_link(league_id: int, team_id: int, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Commissioner: a one-time link that lets this team's manager choose a new password. Shown once; pass it on."""
    try:
        return resets.create_reset(conn, league_id, user["id"], team_id)
    except leagues.LeagueError as e:
        raise HTTPException(e.status, str(e))


@router.get("/password-reset/{token}")
def reset_preview(token: str, request: Request, conn: sqlite3.Connection = Depends(get_db)):
    """Whose password a live link resets (name and a masked email), so they know it's theirs."""
    throttle = request.app.state.login_throttle
    key = f"reset:{_client_ip(request)}"
    if throttle.blocked(key):
        raise HTTPException(429, "too many attempts; try again later")
    try:
        return resets.preview(conn, token)
    except service.AuthError as e:
        throttle.record(key)
        raise HTTPException(e.status, str(e))


@router.post("/password-reset")
def reset_password(body: ResetBody, request: Request, response: Response, conn: sqlite3.Connection = Depends(get_db)):
    """Set a new password with a reset link. Signs out every other session and signs this browser in."""
    throttle = request.app.state.login_throttle
    key = f"reset:{_client_ip(request)}"
    if throttle.blocked(key):
        raise HTTPException(429, "too many attempts; try again later")
    try:
        user_id = resets.use_reset(conn, body.token, body.password)
    except service.AuthError as e:
        if e.status == 404:
            throttle.record(key)
        raise HTTPException(e.status, str(e))
    token = service.create_session(conn, user_id, request.app.state.settings.session_days)
    _set_cookie(request, response, token)
    return _me(conn, service.user_for_token(conn, token))

