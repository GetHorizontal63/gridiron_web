"""Background poller: keeps the cache warm so user requests never wait on ESPN.

It only calls the service, whose TTLs decide whether an upstream call is
actually made (15s during live games, minutes otherwise).
"""

from __future__ import annotations

import asyncio
import logging

from .service import GameDataService

log = logging.getLogger("gamedata.poller")


async def poll_once(service: GameDataService) -> None:
    games = (await service.scoreboard()).data
    for g in games:
        if g.status.state == "in":
            await service.box_score(g.id)


async def run_poller(service: GameDataService, interval: float) -> None:
    while True:
        try:
            await poll_once(service)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("poll failed; will retry")
        await asyncio.sleep(interval)
