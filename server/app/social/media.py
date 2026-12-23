"""Pictures, GIFs and short videos for chat and private messages.

An upload is the raw file as the request body (no multipart, no base64). The type comes from the file's own first bytes,
never from its name. Videos are MP4 / MOV (what phones record) and must be at most 1080p, 30 frames a second and 60
seconds long: read from the file's header (moov box), so no ffmpeg is needed. Files are stored under <data>/media/ with
a random name; that name is the link (GET /api/media/<file>).
"""

from __future__ import annotations

import os
import secrets
import sqlite3
import struct
from pathlib import Path

from ..leagues.service import LeagueError

MAX_BYTES = {"image": 15 * 1024 * 1024, "gif": 15 * 1024 * 1024, "video": 200 * 1024 * 1024}
MAX_UPLOAD = max(MAX_BYTES.values())
VIDEO_LONG_SIDE, VIDEO_SHORT_SIDE, VIDEO_FPS, VIDEO_SECONDS = 1920, 1080, 30.5, 60.5   # a little slack for 29.97 / 60.02
EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif", "video/mp4": "mp4", "video/quicktime": "mov"}
MIME = {v: k for k, v in EXT.items()}


def sniff(head: bytes) -> tuple[str, str] | None:
    """(kind, mime) from a file's first bytes, or None if it isn't a picture, GIF or MP4 / MOV video."""
    if head[:3] == b"\xff\xd8\xff":
        return "image", "image/jpeg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "image", "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image", "image/webp"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif", "image/gif"
    if head[4:8] == b"ftyp":
        return "video", "video/quicktime" if head[8:12] == b"qt  " else "video/mp4"
    return None


# -- the MP4 / MOV header ------------------------------------------------------------------------------------------------------------


def _boxes(f, start: int, end: int):
    """(type, payload start, payload end) of each box between start and end."""
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        hdr = f.read(8)
        if len(hdr) < 8:
            return
        size, typ = struct.unpack(">I4s", hdr)
        body = pos + 8
        if size == 1:
            size = struct.unpack(">Q", f.read(8))[0]
            body += 8
        elif size == 0:
            size = end - pos
        if size < 8:
            return
        yield typ.decode("latin-1"), body, min(pos + size, end)
        pos += size


def _child(f, start, end, typ):
    return next(((s, e) for t, s, e in _boxes(f, start, end) if t == typ), None)


def video_info(path: Path) -> dict:
    """{width, height, fps, seconds} of an MP4 / MOV file's video track. LeagueError if it can't be read."""
    size = path.stat().st_size
    with open(path, "rb") as f:
        moov = _child(f, 0, size, "moov")
        if not moov:
            raise LeagueError("that video can't be read (no header found)", 422)
        seconds = None
        mvhd = _child(f, *moov, "mvhd")
        if mvhd:
            f.seek(mvhd[0])
            v = f.read(1)[0]
            f.seek(mvhd[0] + (20 if v == 1 else 12))
            scale, dur = struct.unpack(">IQ", f.read(12)) if v == 1 else struct.unpack(">II", f.read(8))
            seconds = dur / scale if scale else None
        for t, s, e in _boxes(f, *moov):
            if t != "trak":
                continue
            mdia = _child(f, s, e, "mdia")
            hdlr = mdia and _child(f, *mdia, "hdlr")
            if not hdlr:
                continue
            f.seek(hdlr[0] + 8)
            if f.read(4) != b"vide":
                continue
            tkhd = _child(f, s, e, "tkhd")
            f.seek(tkhd[1] - 8)
            w, h = (x >> 16 for x in struct.unpack(">II", f.read(8)))
            mdhd = _child(f, *mdia, "mdhd")
            f.seek(mdhd[0])
            v = f.read(1)[0]
            f.seek(mdhd[0] + (20 if v == 1 else 12))
            scale, dur = struct.unpack(">IQ", f.read(12)) if v == 1 else struct.unpack(">II", f.read(8))
            minf = _child(f, *mdia, "minf")
            stbl = minf and _child(f, *minf, "stbl")
            stts = stbl and _child(f, *stbl, "stts")
            frames = 0
            if stts:
                f.seek(stts[0] + 4)
                n = struct.unpack(">I", f.read(4))[0]
                for _ in range(min(n, 1_000_000)):
                    count, _delta = struct.unpack(">II", f.read(8))
                    frames += count
            track_seconds = dur / scale if scale else seconds
            fps = frames / track_seconds if frames and track_seconds else None
            return {"width": w, "height": h, "fps": fps, "seconds": track_seconds or seconds}
    raise LeagueError("that file has no video in it", 422)


def check_video(info: dict) -> None:
    w, h = info["width"] or 0, info["height"] or 0
    if max(w, h) > VIDEO_LONG_SIDE or min(w, h) > VIDEO_SHORT_SIDE:
        raise LeagueError(f"videos can be at most 1080p (this one is {w}x{h})", 422)
    if info["fps"] and info["fps"] > VIDEO_FPS:
        raise LeagueError(f"videos can be at most 30 frames a second (this one is {round(info['fps'])})", 422)
    if info["seconds"] and info["seconds"] > VIDEO_SECONDS:
        raise LeagueError(f"videos can be at most 60 seconds long (this one is {round(info['seconds'])})", 422)


# -- storing and reading -------------------------------------------------------------------------------------------------------------


def folder(data_dir) -> Path:
    p = Path(data_dir) / "media"
    p.mkdir(parents=True, exist_ok=True)
    return p


def save(conn: sqlite3.Connection, data_dir, league_id: int, user_id: int, tmp: Path) -> dict:
    """File an upload (already written to `tmp`, which is moved or removed) and return it as messages show it."""
    try:
        with open(tmp, "rb") as f:
            head = f.read(16)
        found = sniff(head)
        if not found:
            raise LeagueError("send a picture (JPEG, PNG, WebP), a GIF or an MP4 / MOV video", 415)
        kind, mime = found
        size = tmp.stat().st_size
        if size > MAX_BYTES[kind]:
            raise LeagueError(f"that {kind} is too big (at most {MAX_BYTES[kind] // (1024 * 1024)} MB)", 413)
        info = {"width": None, "height": None, "seconds": None}
        if kind == "video":
            info = video_info(tmp)
            check_video(info)
        name = f"{secrets.token_hex(16)}.{EXT[mime]}"
        os.replace(tmp, folder(data_dir) / name)
    finally:
        if tmp.exists():
            tmp.unlink()
    mid = conn.execute("INSERT INTO media (league_id, user_id, kind, file, bytes, width, height, seconds) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (league_id, user_id, kind, name, size, info["width"], info["height"], info["seconds"])).lastrowid
    return view(conn.execute("SELECT * FROM media WHERE id = ?", (mid,)).fetchone())


def view(r: sqlite3.Row | None) -> dict | None:
    if r is None:
        return None
    return {"id": r["id"], "kind": r["kind"], "url": f"/api/media/{r['file']}", "width": r["width"], "height": r["height"],
            "seconds": r["seconds"]}


def by_id(conn: sqlite3.Connection, media_id: int | None) -> dict | None:
    return view(conn.execute("SELECT * FROM media WHERE id = ?", (media_id,)).fetchone()) if media_id else None


def attachable(conn: sqlite3.Connection, league_id: int, user_id: int, media_id: int | None) -> int | None:
    """A media id the sender may attach: their own upload, in this league."""
    if media_id is None:
        return None
    r = conn.execute("SELECT id FROM media WHERE id = ? AND league_id = ? AND user_id = ?", (media_id, league_id, user_id)).fetchone()
    if r is None:
        raise LeagueError("that attachment wasn't found", 404)
    return r["id"]


def path_of(data_dir, file: str) -> tuple[Path, str] | None:
    """The stored file for a link, and its type; None for anything that isn't one of ours."""
    stem, _, ext = file.partition(".")
    if len(stem) != 32 or any(c not in "0123456789abcdef" for c in stem) or ext not in MIME:
        return None
    p = folder(data_dir) / file
    return (p, MIME[ext]) if p.is_file() else None
