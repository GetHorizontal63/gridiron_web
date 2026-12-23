"""/api/site (the league's name and logo, public) and /branding/logo (the logo image)."""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..auth.deps import current_user
from ..db import get_db
from . import service

router = APIRouter(tags=["site"])


class NameBody(BaseModel):
    name: str = Field(min_length=2, max_length=80)


class LogoBody(BaseModel):
    filename: str = Field(max_length=200)
    data: str = Field(max_length=3_000_000)           # base64 (a data: URL is fine too)


def _guard(fn, *args):
    try:
        return fn(*args)
    except service.SiteError as e:
        raise HTTPException(e.status, str(e))


def _data_dir(request: Request):
    return request.app.state.settings.db_path.parent


@router.get("/api/site")
def site_info(request: Request, conn: sqlite3.Connection = Depends(get_db)):
    """What every page needs before anything else: the league's name, its logo, and whether setup still has to run."""
    return service.info(conn, _data_dir(request), request.app.state.settings.legacy_db_path)


@router.put("/api/site")
def set_site_name(body: NameBody, request: Request, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _guard(service.require_admin, conn, user["id"])
    with conn:
        _guard(service.set_name, conn, body.name)
    return service.info(conn, _data_dir(request), request.app.state.settings.legacy_db_path)


@router.post("/api/site/logo")
def upload_logo(body: LogoBody, request: Request, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _guard(service.require_admin, conn, user["id"])
    with conn:
        _guard(service.save_logo, conn, _data_dir(request), body.filename, body.data)
    return service.info(conn, _data_dir(request), request.app.state.settings.legacy_db_path)


@router.delete("/api/site/logo")
def reset_logo(request: Request, user=Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _guard(service.require_admin, conn, user["id"])
    with conn:
        service.clear_logo(conn, _data_dir(request))
    return service.info(conn, _data_dir(request), request.app.state.settings.legacy_db_path)


@router.get("/branding/logo", include_in_schema=False)
def logo(request: Request, on: str | None = None, conn: sqlite3.Connection = Depends(get_db)):
    """The league's logo; ?on=dark picks the default artwork's dark-background version (an uploaded logo is used as is)."""
    path, media = _guard(service.logo_file, conn, _data_dir(request), request.app.state.settings.public_dir, on == "dark")
    return FileResponse(path, media_type=media, headers={"Cache-Control": "public, max-age=300",
                                                         "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})


@router.get("/team-logos/{name}", include_in_schema=False)
def team_logo(request: Request, name: str):
    """A manager's uploaded team logo. Names carry a content hash, so they can be cached for good."""
    from ..leagues.service import UPLOADED_LOGO_RE
    if not UPLOADED_LOGO_RE.match(f"team-logos/{name}"):
        raise HTTPException(404, "no such logo")
    path = _data_dir(request) / "team-logos" / name
    if not path.is_file():
        raise HTTPException(404, "no such logo")
    return FileResponse(path, media_type=service.LOGO_TYPES[name.rsplit(".", 1)[-1]],
                        headers={"Cache-Control": "public, max-age=31536000, immutable",
                                 "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
                                 "Access-Control-Allow-Origin": "*"})
