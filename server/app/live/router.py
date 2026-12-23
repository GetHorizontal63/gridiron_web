"""GET /api/leagues/{id}/live: a Server-Sent Events stream of live scores for league members.

Events: "snapshot" (everything, sent first), "scores" (changed matchup totals and player points), "games"
(changed NFL game scores / quarter / clock). A comment line every few seconds keeps proxies from closing it.
Browsers use EventSource, which reconnects by itself and starts again from a fresh snapshot.
"""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from ..auth.deps import current_user
from ..db import connect
from ..leagues import service as leagues

router = APIRouter(prefix="/api/leagues/{league_id}", tags=["live"])


def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


@router.get("/live")
async def live_stream(request: Request, league_id: int, user=Depends(current_user)):
    conn = connect(request.app.state.db_path)           # short-lived: the stream itself must not hold a connection
    try:
        leagues.require_member(conn, league_id, user["id"])
    except leagues.LeagueError as e:
        raise HTTPException(e.status, str(e))
    finally:
        conn.close()
    hub = request.app.state.live
    queue = hub.subscribe(league_id)

    async def stream():
        loop = asyncio.get_running_loop()
        stop_at = loop.time() + hub.max_stream_seconds if hub.max_stream_seconds else None
        try:
            snap = hub.snapshot(league_id)
            yield _sse("snapshot", snap) if snap else ": waiting for live data\n\n"
            while not await request.is_disconnected() and (stop_at is None or loop.time() < stop_at):
                try:
                    event, data = await asyncio.wait_for(queue.get(), timeout=hub.keepalive)
                    yield _sse(event, data)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            hub.unsubscribe(league_id, queue)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
