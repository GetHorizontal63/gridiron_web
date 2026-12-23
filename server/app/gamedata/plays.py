"""Scoring-relevant events that box scores don't break out, read from ESPN play-by-play text.

Extracted: field goals by distance and misses, 2-point conversions (passer/rusher/receiver),
blocked kicks (credited to the blocking defense), real safeties (from the official scoring
plays, so a safety nullified by a penalty is not counted) and accepted penalties with their
yards: on the player named ("PENALTY on BUF-J.Hawes, Offensive Holding, 10 yards") as pen / pen_yd,
and on the team's D/ST as dst_pen / dst_pen_yd when it was on defense or special teams.

Text parsing is inherently fragile, so anything that can't be attributed to a player is
returned in `unmatched` instead of being guessed at.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

FG_RE = re.compile(r"(\d+) yard field goal is (GOOD|No Good|BLOCKED)", re.I)
TWO_PT_RE = re.compile(r"TWO-POINT CONVERSION ATTEMPT\.(?P<body>.*?)ATTEMPT (?P<result>SUCCEEDS|FAILS)", re.I | re.S)
XP_BLOCKED_RE = re.compile(r"extra point is Blocked", re.I)
FORCED_FUMBLE_RE = re.compile(r"FUMBLES \(", re.I)  # "FUMBLES (T.Johnson)": the parenthetical is the forcing defender
PUNT_RE = re.compile(r"punts (\d+) yards? to (\w+) (\d+)", re.I)  # "punts 43 yards to NE 8": landing = 8 from that goal line
RETURN_YARDS_RE = re.compile(r"\bfor (-?\d+) yards?|\bfor no gain", re.I)
# an accepted penalty: "PENALTY on BUF-J.Hawes, Offensive Holding, 10 yards, enforced at BUF 28" (a team foul has no
# name: "PENALTY on ATL, Defensive Too Many Men on Field, 5 yards"); declined and offsetting ones carry no yardage
PENALTY_RE = re.compile(r"PENALTY on (?P<abbr>[A-Z]{2,4})(?:-(?P<who>[^,]+))?,\s*(?P<what>[^,]+?),\s*(?P<yds>\d+) yards?,\s*enforced", re.I)
# play text uses the league's own team codes where they differ from ESPN's abbreviations
_TEXT_ABBR = {"BLT": "BAL", "ARZ": "ARI", "CLV": "CLE", "HST": "HOU", "LA": "LAR", "JAC": "JAX", "WAS": "WSH", "SL": "LAR", "SD": "LAC", "OAK": "LV"}
_SPECIAL = re.compile(r"\b(kicks|punts|field goal|extra point)\b|\((punt|field goal) formation\)", re.I)
_SUFFIX = re.compile(r"\s+(jr|sr|ii|iii|iv|v)\.?$", re.I)


@dataclass
class PlayEvents:
    player_stats: dict[str, dict[str, float]] = field(default_factory=dict)  # player_id -> stat -> n
    team_stats: dict[str, dict[str, float]] = field(default_factory=dict)  # team_id -> stat -> n
    unmatched: list[str] = field(default_factory=list)

    def add_player(self, player_id: str, stat: str, n: float = 1) -> None:
        d = self.player_stats.setdefault(player_id, {})
        d[stat] = d.get(stat, 0) + n

    def add_team(self, team_id: str, stat: str, n: float = 1) -> None:
        d = self.team_stats.setdefault(team_id, {})
        d[stat] = d.get(stat, 0) + n


class NameIndex:
    """Finds a team's player in play text, which abbreviates names as 'F.Last' ("J.Bates")."""

    def __init__(self):
        self._by_team: dict[str, list[tuple[str, str]]] = {}

    def add(self, team_id: str, player_id: str, first: str, last: str) -> None:
        last = _SUFFIX.sub("", last.strip())
        if first and last:
            self._by_team.setdefault(team_id, []).append((f"{first[0]}.{last}".lower(), player_id))

    def find(self, team_id: str | None, text: str, start: int = 0) -> tuple[str, int] | None:
        """(player_id, position in text) of the earliest match of one of the team's players."""
        best = None
        hay = text.lower()
        for key, pid in self._by_team.get(team_id or "", []):
            i = hay.find(key, start)
            if i != -1 and (best is None or i < best[1]):
                best = (pid, i)
        return best


def _team_of(play: dict, kind: str) -> str | None:
    for tp in play.get("teamParticipants", []):
        if tp.get("type") == kind:
            return str(tp["id"])
    return None


def penalties(play: dict, names: NameIndex, abbrs: dict[str, str]) -> list[tuple[str, str | None, float, bool]]:
    """A play's accepted penalties: [(team id, player id or None, yards, counts for the team's D/ST)]. The D/ST owns a
    foul committed on defense or on special teams (kicks, punts, field goals, extra points), either side."""
    status = (((play.get("penalty") or {}).get("status") or {}).get("slug") or "accepted").lower()
    if status != "accepted":
        return []
    text, ptype = play.get("text", ""), (play.get("type") or {}).get("text", "").lower()
    offense = _team_of(play, "offense")
    special = bool(_SPECIAL.search(text)) or any(w in ptype for w in ("kickoff", "punt", "field goal", "extra point"))
    by_abbr = {a.upper(): tid for tid, a in abbrs.items() if a}
    out = []
    for m in PENALTY_RE.finditer(text):
        abbr = m.group("abbr").upper()
        tid = by_abbr.get(abbr) or by_abbr.get(_TEXT_ABBR.get(abbr, "")) or next((t for a, t in by_abbr.items() if a.startswith(abbr) or abbr.startswith(a)), None)
        if tid is None:
            continue
        who = m.group("who")
        pid = (names.find(tid, who.strip()) or (None,))[0] if who else None
        out.append((tid, pid, float(m.group("yds")), special or (offense is not None and tid != offense)))
    return out


def extract(summary: dict, names: NameIndex) -> PlayEvents:
    ev = PlayEvents()
    abbrs = {
        str(c["team"]["id"]): c["team"].get("abbreviation", "")
        for c in (summary.get("header", {}).get("competitions") or [{}])[0].get("competitors", [])
    }
    for drive in summary.get("drives", {}).get("previous", []):
        for play in drive.get("plays", []):
            text = play.get("text", "")
            ptype = play.get("type", {}).get("text", "")
            offense, defense = _team_of(play, "offense"), _team_of(play, "defense")

            # Gate on the play type: text like "...field goal is GOOD... PENALTY... NO PLAY" is a
            # nullified kick and must not count.
            if "field goal" in ptype.lower() and (m := FG_RE.search(text)):
                dist, outcome = int(m.group(1)), m.group(2).lower()
                kicker = names.find(offense, text)
                if kicker is None:
                    ev.unmatched.append(f"kicker: {text[:80]}")
                elif outcome == "good":
                    ev.add_player(kicker[0], "fg_0_39" if dist < 40 else "fg_40_49" if dist < 50 else "fg_50p")
                else:
                    ev.add_player(kicker[0], "fg_miss")
                if outcome == "blocked" and defense:
                    ev.add_team(defense, "blk_kick")
            elif ptype == "Blocked Punt":
                if defense:
                    ev.add_team(defense, "blk_kick")
                if (punter := names.find(offense, text)) is not None:
                    ev.add_player(punter[0], "punt_blocked")
            elif ptype == "Punt":
                _punt(ev, names, play, offense, defense, abbrs)

            if FORCED_FUMBLE_RE.search(text) and "penalty" not in ptype.lower() and defense:
                ev.add_team(defense, "ff")

            if XP_BLOCKED_RE.search(text) and defense:
                ev.add_team(defense, "blk_kick")

            if m := TWO_PT_RE.search(text):
                if m.group("result").upper() == "SUCCEEDS":
                    _two_point(ev, names, offense, m.group("body"), text)

            for tid, pid, yds, dst in penalties(play, names, abbrs):
                if pid:
                    ev.add_player(pid, "pen")
                    ev.add_player(pid, "pen_yd", yds)
                if dst:
                    ev.add_team(tid, "dst_pen")
                    ev.add_team(tid, "dst_pen_yd", yds)
    for sp in summary.get("scoringPlays", []):
        if "safety" in sp.get("text", "").lower() and sp.get("team", {}).get("id"):
            ev.add_team(str(sp["team"]["id"]), "safety")  # credited to the team that scored
    return ev


def _two_point(ev: PlayEvents, names: NameIndex, offense: str | None, body: str, full: str) -> None:
    lower = body.lower()
    if " pass " in lower or lower.strip().startswith("pass"):
        passer = names.find(offense, body)
        after = lower.find("pass to ")
        receiver = names.find(offense, body, after + 8) if after != -1 else None
        if passer:
            ev.add_player(passer[0], "pass_2pt")
        else:
            ev.unmatched.append(f"2pt passer: {full[:80]}")
        if receiver:
            ev.add_player(receiver[0], "rec_2pt")
        else:
            ev.unmatched.append(f"2pt receiver: {full[:80]}")
    else:
        rusher = names.find(offense, body)
        if rusher:
            ev.add_player(rusher[0], "rush_2pt")
        else:
            ev.unmatched.append(f"2pt rusher: {full[:80]}")


def _punt(ev: PlayEvents, names: NameIndex, play: dict, offense: str | None, defense: str | None,
          abbrs: dict[str, str]) -> None:
    text = play.get("text", "")
    punter = names.find(offense, text)
    if punter is None:
        ev.unmatched.append(f"punter: {text[:80]}")
        return
    pid, lower = punter[0], text.lower()
    touchback = "touchback" in lower
    returned = False
    if "fair catch" in lower:
        ev.add_player(pid, "punt_fc")
    elif "out of bounds" in lower and "ran ob" not in lower:
        ev.add_player(pid, "punt_oob")
    elif "downed" in lower:
        ev.add_player(pid, "punt_downed")
    elif touchback:
        ev.add_player(pid, "punt_tb_play")
    else:
        returned = True
        ev.add_player(pid, "punt_ret")
        m = RETURN_YARDS_RE.search(text[lower.find("punts"):])
        if m:
            ev.add_player(pid, "punt_ret_yd", int(m.group(1)) if m.group(1) else 0)

    if not (m := PUNT_RE.search(text)):
        return
    dist, spot_team, spot = int(m.group(1)), m.group(2), int(m.group(3))
    ev.add_player(pid, "punt_60p" if dist >= 60 else "punt_50_59" if dist >= 50 else "punt_40_49" if dist >= 40 else "punt_u40")
    if touchback:
        return
    # Distance of the ball from the receiving team's own goal line, first where the kick came down...
    receiver = abbrs.get(defense or "")
    landed = spot if not receiver or spot_team == receiver else 100 - spot
    # ...and where the play ended (after any return), which ESPN's structured play data gives exactly.
    end = play.get("end") or {}
    ended = 100 - end["yardsToEndzone"] if isinstance(end.get("yardsToEndzone"), (int, float)) else landed
    # ESPN's own "inside the 10" rule can't be reproduced exactly from play data (checked against ESPN's
    # counts: ~87% of games), so this is approximate: a returned punt must be inside at both spots.
    spot_ok = (lambda k: landed <= k and ended <= k) if returned else (lambda k: ended <= k)
    if spot_ok(5):
        ev.add_player(pid, "punt_in5")
    if spot_ok(10):
        ev.add_player(pid, "punt_in10")
