"""Weekly projected fantasy points, scored with the league's own rules.

ESPN's free public fantasy endpoint (no login, no cookies) publishes a projected stat line for every player and week.
Each line is keyed by ESPN stat id, and every scoring rule in scoring/catalog.py names the ESPN stat it counts, so a
projection is sum(rule points x projected stat). Tiered rules (D/ST points and yards allowed, coach margin) come as
probabilities per tier, which makes the same sum their expected value. Lines are cached for a while per season/week.
"""

from __future__ import annotations

import json
import sqlite3
import time

import httpx

from ..scoring import catalog
from ..scoring import service as scoring_rules

URL = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/{season}/segments/0/leaguedefaults/3"
# ESPN's default league has no punter or head coach slots, so it leaves those players out entirely; the season's player
# list carries their projections (same stat ids), so anyone the league defaults skip is asked for there
PLAYERS_URL = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/{season}/players"
TTL = 1800
EXTRA_IDS = {198: (201,), 101: (102,)}        # rules whose ESPN stat is split in two (FG 50-59 + 60+, kick + punt return TD)
_cache: dict[tuple[int, int, int], tuple[float, dict[str, float] | None]] = {}


def _rule_stats() -> list[tuple[str, tuple[int, ...]]]:
    return [(r.key, (r.espn_stat, *EXTRA_IDS.get(r.espn_stat, ()))) for r in catalog.RULES if r.espn_stat is not None]


def score_line(line: dict[str, float], rules: dict[str, float]) -> float:
    total = 0.0
    for key, ids in _rule_stats():
        pts = rules.get(key)
        if pts:
            total += pts * sum(float(line.get(str(i)) or 0) for i in ids)
    return round(total, 2)


async def _fetch(client: httpx.AsyncClient, season: int, week: int, ids: list[int]) -> None:
    flt = {"players": {"filterIds": {"value": ids}, "filterStatsForSourceIds": {"value": [1]},
                       "filterStatsForSplitTypeIds": {"value": [1]}}}    # no "limit": ESPN refuses one without a sort
    r = await client.get(URL.format(season=season), params={"view": "kona_player_info", "scoringPeriodId": week},
                         headers={"X-Fantasy-Filter": json.dumps(flt)})
    r.raise_for_status()
    now = time.monotonic()
    found = set()
    for p in r.json().get("players") or []:
        pl = p.get("player") or {}
        line = _week_line(pl, season, week)
        _cache[(season, week, pl.get("id"))] = (now, line)
        if line:
            found.add(pl.get("id"))
    missing = [pid for pid in ids if pid not in found]
    if missing:
        r = await client.get(PLAYERS_URL.format(season=season), params={"view": "kona_player_info", "scoringPeriodId": week},
                             headers={"X-Fantasy-Filter": json.dumps({**flt["players"], "filterIds": {"value": missing}})})
        r.raise_for_status()
        body = r.json()
        for pl in body if isinstance(body, list) else body.get("players") or []:
            pl = pl.get("player", pl)
            line = _week_line(pl, season, week)
            if line:
                _cache[(season, week, pl.get("id"))] = (now, line)
                found.add(pl.get("id"))
    for pid in set(ids) - found:
        _cache[(season, week, pid)] = (now, None)


def _week_line(pl: dict, season: int, week: int) -> dict[str, float] | None:
    """A player's projected stat line for one week (ESPN statSourceId 1), or None."""
    return next((s.get("stats") or {} for s in pl.get("stats") or []
                 if s.get("statSourceId") == 1 and s.get("scoringPeriodId") == week and s.get("seasonId") == season), None) or None


async def projected_points(conn: sqlite3.Connection, client: httpx.AsyncClient | None, league_id: int, season: int, week: int,
                           player_ids: list[int]) -> dict[int, float | None]:
    """{player_id: projected points for `week`} (None: ESPN has no projection, e.g. a bye). Empty if ESPN is down."""
    now = time.monotonic()
    stale = [pid for pid in dict.fromkeys(player_ids) if not (hit := _cache.get((season, week, pid))) or now - hit[0] > TTL]
    if stale and client is not None:
        try:
            for i in range(0, len(stale), 100):
                await _fetch(client, season, week, stale[i:i + 100])
        except Exception:                           # noqa: BLE001 - a projection must never break the endpoint
            pass                                    # serve what we have
    rules = scoring_rules.rules_at(conn, league_id, week)
    out: dict[int, float | None] = {}
    for pid in player_ids:
        hit = _cache.get((season, week, pid))
        if hit is not None:
            out[pid] = score_line(hit[1], rules) if hit[1] else None
    return out
