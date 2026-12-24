"""Player news from ESPN's free public NFL news feed, matched to the league's players by ESPN athlete id (the
platform's player ids are ESPN ids). Cached for a few minutes; when ESPN can't be reached the last copy is served."""

from __future__ import annotations

import time

import httpx

FEED = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/news?limit=100"
FEEDS = (FEED, FEED.replace("site.api.espn.com", "site.web.api.espn.com"))   # the second when a host answers 403
TTL = 600
_cache: dict = {"at": 0.0, "items": []}


def _items(doc: dict) -> list[dict]:
    out = []
    for a in doc.get("articles") or []:
        ids = [int(c["athleteId"]) for c in a.get("categories") or [] if c.get("type") == "athlete" and c.get("athleteId")]
        teams = [c.get("description") for c in a.get("categories") or [] if c.get("type") == "team" and c.get("description")]
        img = next((i.get("url") for i in a.get("images") or [] if i.get("url")), None)
        out.append({"id": a.get("id") or a.get("dataSourceIdentifier"), "headline": a.get("headline") or "",
                    "description": a.get("description") or "", "published": a.get("published") or a.get("lastModified"),
                    "link": ((a.get("links") or {}).get("web") or {}).get("href"), "image": img,
                    "athlete_ids": ids, "teams": teams, "type": a.get("type")})
    return out


async def feed(client: httpx.AsyncClient | None, clock=time.monotonic) -> list[dict]:
    if _cache["items"] and clock() - _cache["at"] < TTL:
        return _cache["items"]
    if client is None:
        return _cache["items"]
    for url in FEEDS:
        try:
            r = await client.get(url)
            if r.status_code == 403:
                continue                          # this ESPN host refuses us: the other one
            r.raise_for_status()
            _cache["items"], _cache["at"] = _items(r.json()), clock()
        except (httpx.HTTPError, ValueError):
            pass                                  # keep serving the last copy
        break
    return _cache["items"]


def for_players(items: list[dict], players: dict[int, dict]) -> list[dict]:
    """Articles that mention any of `players` ({player_id: {name, position, nfl_team, team_id}}), newest first, each
    with the matched players."""
    out = []
    for a in items:
        hit = [{"player_id": pid, **players[pid]} for pid in a["athlete_ids"] if pid in players]
        if hit:
            out.append({**{k: v for k, v in a.items() if k != "athlete_ids"}, "players": hit})
    out.sort(key=lambda a: a.get("published") or "", reverse=True)
    return out
