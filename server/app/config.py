"""Runtime settings, read from environment variables (GRIDIRON_*). See gridiron.env.example for every setting.

Only the install is configured here: where files live, live-scoring polling, sign-in cookies. League settings
(name, teams, rosters, scoring, schedule, playoffs, waivers, trades) live in the league database and are edited
in the app by the commissioner.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

_SERVER_DIR = Path(__file__).resolve().parents[1]  # <install>/server
_ROOT = _SERVER_DIR.parent                          # <install>/
_PUBLIC_DIR = _ROOT / "web"                         # the website the server hosts
_DATA_DIR = _ROOT / "data"                          # databases (a mounted volume in Docker)


@dataclass(frozen=True)
class Settings:
    public_dir: Path = _PUBLIC_DIR
    poll_enabled: bool = True
    poll_interval: float = 5
    live_interval: float = 15       # seconds between live-scoring writes at game time
    http_timeout: float = 10
    lifecycle_interval: float = 60  # seconds between week lock/finalize checks
    user_agent: str | None = None  # None = the HTTP library's default; ESPN 403s some custom UAs
    db_path: Path = _DATA_DIR / "platform.db"  # writable app state
    legacy_db_path: Path = _DATA_DIR / "league.db"  # optional read-only league history
    cookie_secure: bool = False  # GRIDIRON_COOKIE_SECURE=1 behind HTTPS
    session_days: int = 30
    invite_days: int = 14
    allowed_origins: frozenset[str] = field(default_factory=frozenset)  # extra Origins allowed for writes

    @classmethod
    def from_env(cls) -> "Settings":
        e = os.environ.get
        data = Path(e("GRIDIRON_DATA_DIR", _DATA_DIR))
        return cls(
            public_dir=Path(e("GRIDIRON_WEB_DIR", _PUBLIC_DIR)),
            poll_enabled=e("GRIDIRON_POLL", "1") != "0",
            poll_interval=float(e("GRIDIRON_POLL_INTERVAL", "5")),
            live_interval=float(e("GRIDIRON_LIVE_INTERVAL", "15")),
            http_timeout=float(e("GRIDIRON_HTTP_TIMEOUT", "10")),
            lifecycle_interval=float(e("GRIDIRON_LIFECYCLE_INTERVAL", "60")),
            user_agent=e("GRIDIRON_USER_AGENT") or None,
            db_path=Path(e("GRIDIRON_DB_PATH", data / "platform.db")),
            legacy_db_path=Path(e("GRIDIRON_HISTORY_DB", data / "league.db")),
            cookie_secure=e("GRIDIRON_COOKIE_SECURE", "0") == "1",
            session_days=int(e("GRIDIRON_SESSION_DAYS", "30")),
            invite_days=int(e("GRIDIRON_INVITE_DAYS", "14")),
            allowed_origins=frozenset(o for o in e("GRIDIRON_ALLOWED_ORIGINS", "").split(",") if o),
        )
