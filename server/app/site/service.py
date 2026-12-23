"""Site settings: the league's name and logo shown on every page, and who the site admin is.

The name defaults to "Gridiron Fantasy Football" and the logo to the default artwork in the website's
assets; an admin can change both from Manage League. Uploaded logos are kept in the data folder (`branding/`), so
they survive updates, and are only ever served as images (PNG, JPEG or WebP; never SVG, which can carry script).
"""

from __future__ import annotations

import base64
import sqlite3
from pathlib import Path

DEFAULT_NAME = "Gridiron Fantasy Football"
LOGO_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}
MAX_LOGO_BYTES = 2 * 1024 * 1024
DEFAULT_LOGOS = ("assets/logos/gridiron.png", "assets/logos/gridiron.svg", "assets/logos/logo_2.png")    # whichever the website ships
DEFAULT_LOGOS_DARK = ("assets/logos/gridiron-dark.png",)                  # the default artwork for a dark bar


class SiteError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def get(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM site_settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row and row["value"] is not None else default


def put(conn: sqlite3.Connection, key: str, value: str | None) -> None:
    conn.execute("INSERT INTO site_settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))


def needs_setup(conn: sqlite3.Connection) -> bool:
    """A brand-new install: nobody has an account yet."""
    return conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is None


def is_admin(conn: sqlite3.Connection, user_id: int) -> bool:
    # only the flag: on an install hosting several leagues, another league's commissioner is not the site's admin
    row = conn.execute("SELECT is_admin FROM users WHERE id = ?", (user_id,)).fetchone()
    return bool(row and row["is_admin"])


def require_admin(conn: sqlite3.Connection, user_id: int) -> None:
    if not is_admin(conn, user_id):
        raise SiteError("only the site admin can do this", 403)


def info(conn: sqlite3.Connection, data_dir: Path, history: Path | None) -> dict:
    name = get(conn, "site_name", DEFAULT_NAME) or DEFAULT_NAME
    logo = get(conn, "logo_file")
    has_logo = bool(logo and (data_dir / "branding" / logo).exists())
    return {"name": name, "name_set": get(conn, "site_name") is not None, "logo_url": "/branding/logo" + (f"?v={get(conn, 'logo_version', '1')}" if has_logo else ""),
            "custom_logo": has_logo, "needs_setup": needs_setup(conn),
            "has_history": bool(history and Path(history).exists())}


def set_name(conn: sqlite3.Connection, name: str) -> str:
    name = " ".join((name or "").split())
    if not 2 <= len(name) <= 80:
        raise SiteError("the league name must be 2 to 80 characters")
    put(conn, "site_name", name)
    return name


def read_image(filename: str, data_b64: str) -> tuple[str, bytes]:
    """(extension, bytes) of an uploaded PNG, JPEG or WebP (base64 or a data: URL), checked against its real type."""
    ext = (filename or "").rsplit(".", 1)[-1].lower()
    if ext not in LOGO_TYPES:
        raise SiteError("the logo must be a PNG, JPEG or WebP image")
    try:
        raw = base64.b64decode(data_b64.split(",", 1)[-1], validate=True)
    except (ValueError, TypeError):
        raise SiteError("that file couldn't be read")
    if len(raw) > MAX_LOGO_BYTES:
        raise SiteError("the logo must be 2 MB or smaller")
    magic = {"png": raw.startswith(b"\x89PNG\r\n\x1a\n"), "jpg": raw[:3] == b"\xff\xd8\xff", "jpeg": raw[:3] == b"\xff\xd8\xff",
             "webp": raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"}
    if not magic[ext]:
        raise SiteError("that file isn't the image type its name says")
    return ("jpg" if ext == "jpeg" else ext), raw


def save_logo(conn: sqlite3.Connection, data_dir: Path, filename: str, data_b64: str) -> str:
    ext, raw = read_image(filename, data_b64)
    folder = data_dir / "branding"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"logo.{ext}"
    for old in folder.glob("logo.*"):
        if old.name != name:
            old.unlink()
    (folder / name).write_bytes(raw)
    put(conn, "logo_file", name)
    put(conn, "logo_version", str(int(get(conn, "logo_version", "0") or 0) + 1))
    return name


def clear_logo(conn: sqlite3.Connection, data_dir: Path) -> None:
    for old in (data_dir / "branding").glob("logo.*"):
        old.unlink()
    put(conn, "logo_file", None)
    put(conn, "logo_version", str(int(get(conn, "logo_version", "0") or 0) + 1))


def logo_file(conn: sqlite3.Connection, data_dir: Path, web_dir: Path, dark: bool = False) -> tuple[Path, str]:
    """(file, media type) for the current logo: the uploaded one, or the website's default artwork (its dark-background
    version when `dark`)."""
    name = get(conn, "logo_file")
    if name and (data_dir / "branding" / name).exists():
        return data_dir / "branding" / name, LOGO_TYPES[name.rsplit(".", 1)[-1]]
    for rel in (DEFAULT_LOGOS_DARK if dark else ()) + DEFAULT_LOGOS:
        if (web_dir / rel).exists():
            return web_dir / rel, "image/svg+xml" if rel.endswith(".svg") else "image/png"
    raise SiteError("no logo", 404)
