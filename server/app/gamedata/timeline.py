"""A game's stats play by play: when each stat happened, mapped to the play in ESPN's play-by-play (game center).

ESPN's play objects carry the play id, sequence, quarter, game clock, wall clock, yards gained (statYardage), the
running score and the offense/defense teams, but not the players. Players come from the play text, which names them
as "F.Last" (the same reading the box score's play-derived stats use). Each play gets:
  players   {espn player id: {stat: change}}   what the play added to each player's line
  teams     {espn team id: {stat: value}}      each team's defense/coach line after the play (cumulative)

Play text can't be read perfectly (laterals, odd penalty wording, a name that isn't found), so the timeline is
reconciled with the box score: whatever a player's (or team's) plays don't add up to is put on the last play that
player was in (the game's last play if none). Summed over the plays, every line equals the box score exactly, so
fantasy points scored play by play always add up to the game's real total.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from .plays import FG_RE, NameIndex, penalties

TEAM_COUNTING = ("sack", "int", "fum_rec", "ff", "blk_kick", "safety", "def_td", "int_td", "fum_td", "kr", "kr_td",
                 "kr_yd", "pr", "pr_td", "pr_yd", "dst_pen", "dst_pen_yd")
TEAM_RESULT = ("win", "loss", "tie")

_NO_PLAY = re.compile(r"\bNo Play\b", re.I)
_FUMBLE = re.compile(r"\bFUMBLES\b", re.I)
_RECOVERED_BY = re.compile(r"RECOVERED by ([A-Z]{2,3})\b", re.I)
_RETURN = re.compile(r"\bfor (-?\d+) yards?|\bfor no gain", re.I)
_XP_GOOD = re.compile(r"extra point is GOOD", re.I)
_XP_MISS = re.compile(r"extra point is (No Good|Blocked)", re.I)
_TO = re.compile(r"\bto\b", re.I)


@dataclass
class Play:
    id: str
    seq: int
    period: int
    clock: str | None
    wallclock: str | None
    type: str
    text: str
    home_score: int
    away_score: int
    scoring: bool
    offense: str | None = None
    players: dict[str, dict[str, float]] = field(default_factory=dict)
    teams: dict[str, dict[str, float]] = field(default_factory=dict)
    involved: set[str] = field(default_factory=set)

    def add(self, pid: str | None, stat: str, n: float = 1.0) -> None:
        if not pid or not n:
            return
        d = self.players.setdefault(pid, {})
        d[stat] = d.get(stat, 0.0) + n
        self.involved.add(pid)


_ROLE_KEYS = ("pass_att", "rush_att", "rec_tgt", "rec", "kr", "pr", "punts", "fga", "xpa")
_activity: dict[str, float] = {}             # player id -> how much of the ball he had (to tell "C.Williams" apart)


def _all_names(names: NameIndex, team: str | None, text: str) -> list[tuple[int, str]]:
    """[(position in text, player id)] of every one of the team's players the text names, in order. Two teammates
    abbreviated alike ("C.Williams": Caleb and Chris) resolve to the one with the ball in the box score."""
    hay = text.lower()
    at: dict[int, list[str]] = {}
    for key, pid in names._by_team.get(team or "", []):
        start = 0
        while (i := hay.find(key, start)) != -1:
            end = i + len(key)
            if end >= len(hay) or not hay[end].isalpha():      # "J.Allen" is not "J.Allenby"
                at.setdefault(i, []).append(pid)
            start = end
    return sorted((i, max(pids, key=lambda x: _activity.get(x, 0.0))) for i, pids in at.items())


def _first_after(found: list[tuple[int, str]], pos: int) -> str | None:
    return next((pid for i, pid in found if i > pos), None)


def _last_before(found: list[tuple[int, str]], pos: int) -> str | None:
    best = None
    for i, pid in found:
        if i < pos:
            best = pid
    return best


def _team_ids(play: dict) -> tuple[str | None, str | None]:
    off = dfn = None
    for t in play.get("teamParticipants") or []:
        if t.get("type") == "offense":
            off = str(t.get("id"))
        elif t.get("type") == "defense":
            dfn = str(t.get("id"))
    if off is None:
        off = str(((play.get("start") or {}).get("team") or {}).get("id") or "") or None
    return off, dfn


_PASS = re.compile(r"\bpass\b", re.I)
_SACKED = re.compile(r"\bsacked\b", re.I)
_KICKS = re.compile(r"\b(kicks|punts)\b", re.I)
_AFTER = re.compile(r"TWO-POINT CONVERSION|extra point|\bPENALTY\b|\bLateral\b", re.I)
_OFFENSIVE = ("rush", "pass", "sack", "fumble recovery", "passing touchdown", "rushing touchdown")


def _yards_after(text: str, pos: int) -> float | None:
    m = _RETURN.search(text, pos)
    return None if m is None else float(m.group(1) or 0)


_FOUL = re.compile(r"PENALTY on (\w+)-.*?enforced at (\w+) (\d+)", re.I | re.S)


def _to_foul(raw: dict, text: str, offense: str | None, abbrs: dict, gained: float) -> float:
    """An offensive foul past the line (holding on a long run): the stats count the yards up to the spot of the foul."""
    m = _FOUL.search(text)
    start = (raw.get("start") or {}).get("yardsToEndzone")
    if not m or start is None or m.group(1).upper() != abbrs.get(offense, "").upper():
        return gained
    n = int(m.group(3))
    spot = 100 - n if m.group(2).upper() == abbrs.get(offense, "").upper() else n
    to_spot = start - spot
    return float(to_spot) if 0 <= to_spot < gained else gained


def _read_play(p: Play, raw: dict, names: NameIndex, offense: str | None, defense: str | None, other) -> None:
    text, ptype = p.text, p.type
    low = ptype.lower()
    yards = float(raw.get("statYardage") or 0)
    off_names = _all_names(names, offense, text)
    def_names = _all_names(names, defense, text)
    for _, pid in off_names + def_names:
        p.involved.add(pid)
    if _NO_PLAY.search(text) or low == "penalty" or "timeout" in low or low.startswith("end ") or "warning" in low:
        return
    # what the ball carrier did on a fumble play is in its text ("J.Cook left tackle ... for 9 yards ... FUMBLES")
    fumble = _FUMBLE.search(text)
    # the play itself: what comes before a fumble, the extra point / two-point try, or a penalty
    cut = [m.start() for m in (fumble, _AFTER.search(text)) if m]
    head = text[:min(cut)] if cut else text
    td = "touchdown" in low and not fumble
    as_pass = low.startswith("pass") or (not low.startswith("rush") and bool(_PASS.search(head)))

    if "interception" in low:
        passer = off_names[0][1] if off_names else None
        p.add(passer, "pass_att"), p.add(passer, "pass_int")
        other["team"][defense]["int"] += 1
        if "touchdown" in low:
            other["team"][defense]["int_td"] += 1
            other["team"][defense]["def_td"] += 1
    elif low == "sack" or (low.startswith("fumble recovery") and _SACKED.search(head)):
        passer = off_names[0][1] if off_names else None
        y = _yards_after(head, 0)
        p.add(passer, "pass_sack"), p.add(passer, "pass_sack_yd", -(y if y is not None else yards))
        other["team"][defense]["sack"] += 1
    elif low.startswith(_OFFENSIVE) and off_names and not _KICKS.search(head):
        if as_pass:
            passer = off_names[0][1]
            m = _TO.search(head, off_names[0][0])
            receiver = _first_after(off_names, m.start()) if m else None
            p.add(passer, "pass_att")
            if receiver:
                p.add(receiver, "rec_tgt")
            if "incomplet" not in head.lower() and "incompletion" not in low:
                y = _yards_after(head, m.start() if m else 0)
                y = yards if y is None else _to_foul(raw, text, offense, other["abbr"], y)
                p.add(passer, "pass_cmp"), p.add(passer, "pass_yd", y)
                p.add(receiver, "rec"), p.add(receiver, "rec_yd", y)
                if td:
                    p.add(passer, "pass_td"), p.add(receiver, "rec_td")
        else:
            rusher = off_names[0][1]
            y = _yards_after(head, off_names[0][0])
            y = yards if y is None else _to_foul(raw, text, offense, other["abbr"], y)
            p.add(rusher, "rush_att"), p.add(rusher, "rush_yd", y)
            if td:
                p.add(rusher, "rush_td")
    elif "field goal" in low and (m := FG_RE.search(text)):
        kicker = off_names[0][1] if off_names else None
        dist, outcome = int(m.group(1)), m.group(2).lower()
        p.add(kicker, "fga")
        if outcome == "good":
            p.add(kicker, "fgm"), p.add(kicker, "fg_0_39" if dist < 40 else "fg_40_49" if dist < 50 else "fg_50p")
        else:
            p.add(kicker, "fg_miss")
            if outcome == "blocked" and defense:
                other["team"][defense]["blk_kick"] += 1
    elif low.startswith("kickoff") or low.startswith("punt"):
        # ESPN's offense/defense on kicks isn't consistent: the kicker is the first player named, the returner the first
        # player of the other team named after him
        kind = "kr" if low.startswith("kickoff") else "pr"
        both = sorted([(i, pid, offense) for i, pid in off_names] + [(i, pid, defense) for i, pid in def_names])
        if both:
            _, kicker, kteam = both[0]
            rteam = defense if kteam == offense else offense
            ret = next(((i, pid) for i, pid, t in both if t == rteam), None)
            if kind == "pr" and low.startswith("punt"):
                p.add(kicker, "punts")
                if (km := re.search(r"punts (\d+) yards?", text, re.I)):
                    p.add(kicker, "punt_yd", float(km.group(1)))
            if ret and "fair catch" not in text.lower() and "touchback" not in text.lower():
                y = _yards_after(head, ret[0])
                if y is not None:
                    p.add(ret[1], kind), p.add(ret[1], f"{kind}_yd", y)
                if "touchdown" in low:
                    p.add(ret[1], f"{kind}_td")
                    other["team"][rteam][f"{kind}_td"] += 1

    # extra points after a touchdown: the kicker is named before "extra point"
    m = _XP_GOOD.search(text) or _XP_MISS.search(text)
    if m:
        kicker = _last_before(_all_names(names, offense, text) + _all_names(names, defense, text), m.start())
        p.add(kicker, "xpa")
        if _XP_GOOD.search(text):
            p.add(kicker, "xpm")
    # a fumble: the ball carrier is the last player of the team with the ball named before "FUMBLES"
    if fumble:
        carrier = _last_before(off_names, fumble.start())
        holder, opp = offense, defense
        if carrier is None:
            carrier, holder, opp = _last_before(def_names, fumble.start()), defense, offense
        p.add(carrier, "fum")
        r = _RECOVERED_BY.search(text, fumble.end())
        if r and holder and r.group(1).upper() != other["abbr"].get(holder, "").upper():
            p.add(carrier, "fum_lost")
            if opp in other["team"]:
                other["team"][opp]["fum_rec"] += 1
                if "touchdown" in low:
                    other["team"][opp]["fum_td"] += 1
                    other["team"][opp]["def_td"] += 1


def build(summary: dict, names: NameIndex, box_players: dict[str, dict[str, float]], box_teams: dict[str, dict[str, float]],
          home_id: str, away_id: str, completed: bool) -> list[Play]:
    """The game's plays in order, each with what it added to every player's line and every team's defense/coach line
    after it, reconciled with the box score (`box_players`/`box_teams`, the game's current lines)."""
    abbrs = {str(c["team"]["id"]): c["team"].get("abbreviation", "")
             for c in (summary.get("header", {}).get("competitions") or [{}])[0].get("competitors", [])}
    raw_plays = [pl for d in (summary.get("drives") or {}).get("previous", []) for pl in d.get("plays", [])]
    cur = (summary.get("drives") or {}).get("current")
    if cur:
        seen = {pl.get("id") for pl in raw_plays}
        raw_plays += [pl for pl in cur.get("plays", []) if pl.get("id") not in seen]
    raw_plays.sort(key=lambda pl: int(pl.get("sequenceNumber") or 0))

    _activity.clear()
    _activity.update({pid: sum(line.get(k, 0.0) for k in _ROLE_KEYS) for pid, line in box_players.items()})
    counts = {home_id: defaultdict(float), away_id: defaultdict(float)}
    other = {"team": counts, "abbr": abbrs}
    yards_allowed = {home_id: 0.0, away_id: 0.0}
    plays: list[Play] = []
    for raw in raw_plays:
        offense, defense = _team_ids(raw)
        if defense is None and offense in (home_id, away_id):
            defense = away_id if offense == home_id else home_id
        p = Play(id=str(raw.get("id")), seq=int(raw.get("sequenceNumber") or 0), period=int((raw.get("period") or {}).get("number") or 0),
                 clock=(raw.get("clock") or {}).get("displayValue"), wallclock=raw.get("wallclock"),
                 type=(raw.get("type") or {}).get("text", ""), text=raw.get("text", ""),
                 home_score=int(raw.get("homeScore") or 0), away_score=int(raw.get("awayScore") or 0),
                 scoring=bool(raw.get("scoringPlay")), offense=offense)
        for tid, pid, yds, dst in penalties(raw, names, abbrs):   # a flag counts even on a play that didn't stand
            p.add(pid, "pen")
            p.add(pid, "pen_yd", yds)
            if dst and tid in counts:
                counts[tid]["dst_pen"] += 1
                counts[tid]["dst_pen_yd"] += yds
        if defense in counts:
            _read_play(p, raw, names, offense, defense, other)
            low = p.type.lower()
            if offense in yards_allowed and not _NO_PLAY.search(p.text) and (low.startswith("rush") or low.startswith("pass") or low == "sack"
                                                                             or low == "passing touchdown"):
                yards_allowed[defense] += float(raw.get("statYardage") or 0)
        for tid, opp in ((home_id, away_id), (away_id, home_id)):
            mine = p.home_score if tid == home_id else p.away_score
            theirs = p.away_score if tid == home_id else p.home_score
            o = counts[opp]
            scored_on_us = 6 * (o["int_td"] + o["fum_td"] + o["kr_td"] + o["pr_td"]) + 2 * o["safety"]
            p.teams[tid] = {**{k: counts[tid][k] for k in TEAM_COUNTING}, "points_allowed": float(theirs), "points_scored": float(mine),
                            "margin": float(mine - theirs), "points_allowed_adj": max(float(theirs) - scored_on_us, 0.0),
                            "yards_allowed": yards_allowed[tid], "win": 0.0, "loss": 0.0, "tie": 0.0}
        plays.append(p)
    if not plays:
        return []
    _reconcile(plays, box_players, box_teams, completed)
    return plays


def _reconcile(plays: list[Play], box_players: dict, box_teams: dict, completed: bool) -> None:
    last_in: dict[str, int] = {}
    for i, p in enumerate(plays):
        for pid in p.involved:
            last_in[pid] = i
    sums: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for p in plays:
        for pid, d in p.players.items():
            for k, v in d.items():
                sums[pid][k] += v
    end = len(plays) - 1
    for pid, line in box_players.items():
        i = last_in.get(pid, end)
        for k in set(line) | set(sums.get(pid, {})):
            diff = line.get(k, 0.0) - sums[pid].get(k, 0.0)
            if abs(diff) > 1e-9:
                d = plays[i].players.setdefault(pid, {})
                d[k] = d.get(k, 0.0) + diff
    for pid in list(sums):                     # credited to a player the box score doesn't list: take it back
        if pid not in box_players:
            for p in plays:
                p.players.pop(pid, None)
    # teams: the last play's line is the box score's; counting stats a play missed land on the last play
    last = plays[-1]
    for tid, line in box_teams.items():
        if tid not in last.teams:
            continue
        last.teams[tid].update({k: v for k, v in line.items() if isinstance(v, (int, float))})
        for k in TEAM_RESULT:
            last.teams[tid][k] = float(line.get(k, 0.0)) if completed else 0.0


def as_dicts(plays: list[Play]) -> list[dict]:
    return [{"id": p.id, "seq": p.seq, "period": p.period, "clock": p.clock, "wallclock": p.wallclock, "type": p.type, "text": p.text,
             "home_score": p.home_score, "away_score": p.away_score, "scoring": p.scoring, "offense": p.offense,
             "players": p.players, "teams": p.teams} for p in plays]
