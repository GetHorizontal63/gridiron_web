"""Chat, message board, power rankings, achievements and the draft recap.

Everything here is league-scoped: callers check membership first (router). Writers are identified by user; the team
shown beside a message is the one that user manages in the league (a commissioner without a team shows none).
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..db import transaction
from ..leagues.service import LeagueError, role_in
from ..notifications.service import notify_users

CHAT_MAX = 1000          # characters in one chat message
POST_TITLE_MAX = 120
POST_BODY_MAX = 5000
REPLY_MAX = 2000
CHAT_PER_MINUTE = 20     # flood guard per person


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _clean(text: str | None, limit: int, what: str) -> str:
    s = (text or "").strip()
    if not s:
        raise LeagueError(f"{what} can't be empty", 422)
    if len(s) > limit:
        raise LeagueError(f"{what} is too long (at most {limit} characters)", 422)
    return s


def _my_team(conn: sqlite3.Connection, league_id: int, user_id: int) -> int | None:
    r = conn.execute("SELECT id FROM teams WHERE league_id = ? AND user_id = ? ORDER BY id LIMIT 1", (league_id, user_id)).fetchone()
    return r["id"] if r else None


_BOARD = "/pages/my-team.html#/league/board"


def _by(conn: sqlite3.Connection, league_id: int, user_id: int) -> str:
    """How a writer is named in a notification: their team, else their name."""
    r = conn.execute("""SELECT COALESCE((SELECT name FROM teams WHERE league_id = ? AND user_id = ? ORDER BY id LIMIT 1),
                                         (SELECT display_name FROM users WHERE id = ?))""", (league_id, user_id, user_id)).fetchone()
    return r[0] or "A member"


_AUTHOR = """u.display_name AS author, t.id AS team_id, t.name AS team_name, t.abbrev AS team_abbrev, t.logo AS team_logo,
             t.owner_name AS owner_name"""


def _author(r: sqlite3.Row, user_id: int) -> dict:
    return {"author": r["author"], "mine": r["user_id"] == user_id,
            "team": None if r["team_id"] is None else {"team_id": r["team_id"], "name": r["team_name"], "abbrev": r["team_abbrev"],
                                                       "logo": r["team_logo"], "owner_name": r["owner_name"]}}


# -- chat ---------------------------------------------------------------------------------------------------------------------------


def chat_messages(conn: sqlite3.Connection, league_id: int, user_id: int, after: int = 0, before: int | None = None,
                  limit: int = 50) -> dict:
    """Newest `limit` messages (oldest first in the list). `after`: only newer than that id (polling);
    `before`: older than that id (scrolling back)."""
    where, args = "m.league_id = ? AND m.deleted_at IS NULL", [league_id]
    if after:
        where += " AND m.id > ?"
        args.append(after)
    if before:
        where += " AND m.id < ?"
        args.append(before)
    rows = conn.execute(
        f"""SELECT m.id, m.user_id, m.body, m.created_at, m.media_id, {_AUTHOR}
            FROM chat_messages m JOIN users u ON u.id = m.user_id LEFT JOIN teams t ON t.id = m.team_id
            WHERE {where} ORDER BY m.id DESC LIMIT ?""", (*args, limit)).fetchall()
    latest = conn.execute("SELECT MAX(id) FROM chat_messages WHERE league_id = ? AND deleted_at IS NULL", (league_id,)).fetchone()[0]
    from . import media
    msgs = [{"id": r["id"], "body": r["body"], "at": r["created_at"], "media": media.by_id(conn, r["media_id"]), **_author(r, user_id)}
            for r in reversed(rows)]
    return {"messages": msgs, "latest_id": latest or 0, "more": len(rows) == limit}


def post_chat(conn: sqlite3.Connection, league_id: int, user_id: int, body: str, media_id: int | None = None) -> dict:
    from . import media
    mid_media = media.attachable(conn, league_id, user_id, media_id)
    text = (body or "").strip()[:CHAT_MAX + 1] if mid_media else _clean(body, CHAT_MAX, "message")
    if len(text) > CHAT_MAX:
        raise LeagueError(f"message is too long (at most {CHAT_MAX} characters)", 422)
    since = (datetime.now(timezone.utc) - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%S")
    recent = conn.execute("SELECT COUNT(*) FROM chat_messages WHERE league_id = ? AND user_id = ? AND created_at >= ?",
                          (league_id, user_id, since)).fetchone()[0]
    if recent >= CHAT_PER_MINUTE:
        raise LeagueError("slow down: too many messages in the last minute", 429)
    with transaction(conn):
        mid = conn.execute("INSERT INTO chat_messages (league_id, user_id, team_id, body, created_at, media_id) VALUES (?, ?, ?, ?, ?, ?)",
                           (league_id, user_id, _my_team(conn, league_id, user_id), text, _now(), mid_media)).lastrowid
    return chat_messages(conn, league_id, user_id, after=mid - 1, limit=1)["messages"][0]


def delete_chat(conn: sqlite3.Connection, league_id: int, user_id: int, message_id: int) -> None:
    r = conn.execute("SELECT user_id FROM chat_messages WHERE id = ? AND league_id = ? AND deleted_at IS NULL",
                     (message_id, league_id)).fetchone()
    if r is None:
        raise LeagueError("message not found", 404)
    if r["user_id"] != user_id and role_in(conn, league_id, user_id) != "commissioner":
        raise LeagueError("you can only delete your own messages", 403)
    conn.execute("UPDATE chat_messages SET deleted_at = ? WHERE id = ?", (_now(), message_id))


# -- message board ------------------------------------------------------------------------------------------------------------------


def board(conn: sqlite3.Connection, league_id: int, user_id: int, limit: int = 100) -> list[dict]:
    rows = conn.execute(
        f"""SELECT p.id, p.user_id, p.title, p.body, p.pinned, p.created_at, p.updated_at, {_AUTHOR},
                   (SELECT COUNT(*) FROM board_replies r WHERE r.post_id = p.id AND r.deleted_at IS NULL) AS replies
            FROM board_posts p JOIN users u ON u.id = p.user_id LEFT JOIN teams t ON t.id = p.team_id
            WHERE p.league_id = ? AND p.deleted_at IS NULL ORDER BY p.pinned DESC, p.updated_at DESC LIMIT ?""",
        (league_id, limit)).fetchall()
    return [{"id": r["id"], "title": r["title"], "preview": r["body"][:240], "pinned": bool(r["pinned"]),
             "at": r["created_at"], "active_at": r["updated_at"], "replies": r["replies"], **_author(r, user_id)} for r in rows]


def board_post(conn: sqlite3.Connection, league_id: int, user_id: int, post_id: int) -> dict:
    p = conn.execute(
        f"""SELECT p.id, p.user_id, p.title, p.body, p.pinned, p.created_at, {_AUTHOR}
            FROM board_posts p JOIN users u ON u.id = p.user_id LEFT JOIN teams t ON t.id = p.team_id
            WHERE p.id = ? AND p.league_id = ? AND p.deleted_at IS NULL""", (post_id, league_id)).fetchone()
    if p is None:
        raise LeagueError("post not found", 404)
    replies = conn.execute(
        f"""SELECT r.id, r.user_id, r.body, r.created_at, {_AUTHOR}
            FROM board_replies r JOIN users u ON u.id = r.user_id LEFT JOIN teams t ON t.id = r.team_id
            WHERE r.post_id = ? AND r.deleted_at IS NULL ORDER BY r.id""", (post_id,)).fetchall()
    return {"id": p["id"], "title": p["title"], "body": p["body"], "pinned": bool(p["pinned"]), "at": p["created_at"],
            **_author(p, user_id),
            "replies": [{"id": r["id"], "body": r["body"], "at": r["created_at"], **_author(r, user_id)} for r in replies]}


def create_post(conn: sqlite3.Connection, league_id: int, user_id: int, title: str, body: str) -> dict:
    title, body = _clean(title, POST_TITLE_MAX, "title"), _clean(body, POST_BODY_MAX, "post")
    now = _now()
    with transaction(conn):
        pid = conn.execute("INSERT INTO board_posts (league_id, user_id, team_id, title, body, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                           (league_id, user_id, _my_team(conn, league_id, user_id), title, body, now, now)).lastrowid
        # the whole league hears about a new post
        everyone = [r["user_id"] for r in conn.execute("SELECT user_id FROM league_members WHERE league_id = ? AND user_id != ?", (league_id, user_id))]
        notify_users(conn, league_id, everyone, "board_post", f"{_by(conn, league_id, user_id)} posted: {title}", body[:200], _BOARD)
    return board_post(conn, league_id, user_id, pid)


def reply(conn: sqlite3.Connection, league_id: int, user_id: int, post_id: int, body: str) -> dict:
    body = _clean(body, REPLY_MAX, "reply")
    board_post(conn, league_id, user_id, post_id)         # 404 if gone
    now = _now()
    with transaction(conn):
        conn.execute("INSERT INTO board_replies (post_id, user_id, team_id, body, created_at) VALUES (?, ?, ?, ?, ?)",
                     (post_id, user_id, _my_team(conn, league_id, user_id), body, now))
        conn.execute("UPDATE board_posts SET updated_at = ? WHERE id = ?", (now, post_id))
        # a reply: whoever wrote the post or replied to it before
        post = conn.execute("SELECT user_id, title FROM board_posts WHERE id = ?", (post_id,)).fetchone()
        thread = {post["user_id"]} | {r["user_id"] for r in conn.execute(
            "SELECT user_id FROM board_replies WHERE post_id = ? AND deleted_at IS NULL", (post_id,))}
        notify_users(conn, league_id, thread - {user_id}, "board_reply", f"{_by(conn, league_id, user_id)} replied to \u201c{post['title']}\u201d",
                     body[:200], _BOARD)
    return board_post(conn, league_id, user_id, post_id)


def delete_post(conn: sqlite3.Connection, league_id: int, user_id: int, post_id: int) -> None:
    r = conn.execute("SELECT user_id FROM board_posts WHERE id = ? AND league_id = ? AND deleted_at IS NULL", (post_id, league_id)).fetchone()
    if r is None:
        raise LeagueError("post not found", 404)
    if r["user_id"] != user_id and role_in(conn, league_id, user_id) != "commissioner":
        raise LeagueError("you can only delete your own posts", 403)
    conn.execute("UPDATE board_posts SET deleted_at = ? WHERE id = ?", (_now(), post_id))


def delete_reply(conn: sqlite3.Connection, league_id: int, user_id: int, reply_id: int) -> None:
    r = conn.execute("""SELECT r.user_id FROM board_replies r JOIN board_posts p ON p.id = r.post_id
                        WHERE r.id = ? AND p.league_id = ? AND r.deleted_at IS NULL""", (reply_id, league_id)).fetchone()
    if r is None:
        raise LeagueError("reply not found", 404)
    if r["user_id"] != user_id and role_in(conn, league_id, user_id) != "commissioner":
        raise LeagueError("you can only delete your own replies", 403)
    conn.execute("UPDATE board_replies SET deleted_at = ? WHERE id = ?", (_now(), reply_id))


def pin_post(conn: sqlite3.Connection, league_id: int, user_id: int, post_id: int, pinned: bool) -> dict:
    if role_in(conn, league_id, user_id) != "commissioner":
        raise LeagueError("commissioner only", 403)
    if conn.execute("UPDATE board_posts SET pinned = ? WHERE id = ? AND league_id = ? AND deleted_at IS NULL",
                    (int(pinned), post_id, league_id)).rowcount == 0:
        raise LeagueError("post not found", 404)
    return board_post(conn, league_id, user_id, post_id)


# -- results the rankings and achievements are built from -----------------------------------------------------------------------


def _teams(conn: sqlite3.Connection, league_id: int) -> dict[int, dict]:
    return {r["id"]: dict(r) for r in conn.execute(
        "SELECT id, name, abbrev, logo, owner_name, division_id FROM teams WHERE league_id = ?", (league_id,))}


def _results(conn: sqlite3.Connection, league_id: int) -> tuple[dict[int, dict[int, float]], list[dict]]:
    """({week: {team_id: score}}, [regular-season games with both scores]) for finalized weeks only."""
    lg = conn.execute("SELECT finalized_week FROM leagues WHERE id = ?", (league_id,)).fetchone()
    last = lg["finalized_week"] if lg else 0
    scores: dict[int, dict[int, float]] = defaultdict(dict)
    games = []
    for g in conn.execute(
            """SELECT week, phase, home_team_id, away_team_id, home_score, away_score FROM matchups
               WHERE league_id = ? AND week <= ? AND home_score IS NOT NULL AND away_score IS NOT NULL ORDER BY week, id""",
            (league_id, last)):
        scores[g["week"]][g["home_team_id"]] = g["home_score"]
        scores[g["week"]][g["away_team_id"]] = g["away_score"]
        if g["phase"] == "regular":
            games.append(dict(g))
    for r in conn.execute("SELECT week, team_id, score FROM team_week_scores WHERE league_id = ? AND week <= ?", (league_id, last)):
        scores[r["week"]].setdefault(r["team_id"], r["score"])
    return dict(scores), games


def _one(x: float) -> float:
    return round(x + 0.0, 1)


# -- power rankings ---------------------------------------------------------------------------------------------------------------


def _power_table(teams: dict[int, dict], scores: dict[int, dict[int, float]], games: list[dict], through: int) -> list[dict]:
    weeks = sorted(w for w in scores if w <= through)
    rows = {tid: {"team_id": tid, "wins": 0, "losses": 0, "ties": 0, "ap_w": 0, "ap_l": 0, "ap_t": 0, "pts": [], "results": []}
            for tid in teams}
    for g in games:
        if g["week"] > through:
            continue
        for me, opp, a, b in ((g["home_team_id"], g["away_team_id"], g["home_score"], g["away_score"]),
                              (g["away_team_id"], g["home_team_id"], g["away_score"], g["home_score"])):
            if me not in rows:
                continue
            k = "wins" if a > b else "losses" if a < b else "ties"
            rows[me][k] += 1
            rows[me]["results"].append(k[0].upper())
    for w in weeks:
        wk = {t: s for t, s in scores[w].items() if t in rows}
        for t, s in wk.items():
            rows[t]["pts"].append(s)
            for o, os_ in wk.items():
                if o == t:
                    continue
                rows[t]["ap_w" if s > os_ else "ap_l" if s < os_ else "ap_t"] += 1
    out = []
    for r in rows.values():
        played = r["wins"] + r["losses"] + r["ties"]
        ap = r["ap_w"] + r["ap_l"] + r["ap_t"]
        pts = r["pts"]
        out.append({**r, "pct": (r["wins"] + r["ties"] / 2) / played if played else 0.0,
                    "ap_pct": (r["ap_w"] + r["ap_t"] / 2) / ap if ap else 0.0,
                    "ppg": sum(pts) / len(pts) if pts else 0.0,
                    "last3": sum(pts[-3:]) / len(pts[-3:]) if pts else 0.0})

    def norm(key):
        vals = [r[key] for r in out]
        lo, hi = (min(vals), max(vals)) if vals else (0, 0)
        return {r["team_id"]: (r[key] - lo) / (hi - lo) if hi > lo else 0.5 for r in out}

    ppg, last3 = norm("ppg"), norm("last3")
    for r in out:
        r["power"] = 100 * (0.35 * r["ap_pct"] + 0.25 * r["pct"] + 0.25 * ppg[r["team_id"]] + 0.15 * last3[r["team_id"]])
    out.sort(key=lambda r: (-r["power"], -r["ppg"], r["team_id"]))
    for i, r in enumerate(out, 1):
        r["rank"] = i
    return out


def _streak(results: list[str]) -> str:
    if not results:
        return ""
    last, n = results[-1], 0
    for x in reversed(results):
        if x != last:
            break
        n += 1
    return f"{last}{n}"


def power_rankings(conn: sqlite3.Connection, league_id: int) -> dict:
    """Rank = 35% all-play win rate + 25% real win rate + 25% points per game + 15% last three weeks (both scaled
    0-1 across the league). Previous rank is the same formula one week earlier."""
    teams = _teams(conn, league_id)
    scores, games = _results(conn, league_id)
    through = max(scores) if scores else 0
    now = _power_table(teams, scores, games, through)
    before = {r["team_id"]: r["rank"] for r in _power_table(teams, scores, games, through - 1)} if through > 1 else {}
    top_ap = max((r["ap_pct"] for r in now), default=0)
    top_l3 = max((r["last3"] for r in now), default=0)
    out = []
    for r in now:
        t = teams[r["team_id"]]
        notes = []
        if r["ap_pct"] == top_ap and r["ap_pct"] > 0:
            notes.append("best all-play record")
        if r["last3"] == top_l3 and r["last3"] > 0:
            notes.append("hottest team over the last three weeks")
        st = _streak(r["results"])
        if st and int(st[1:]) >= 3:
            notes.append(("won" if st[0] == "W" else "lost" if st[0] == "L" else "tied") + f" {st[1:]} straight")
        luck = r["pct"] - r["ap_pct"]
        if abs(luck) >= 0.2 and r["wins"] + r["losses"] >= 3:
            notes.append("record better than the scoring" if luck > 0 else "scoring better than the record")
        prev = before.get(r["team_id"])
        out.append({"rank": r["rank"], "prev_rank": prev, "change": (prev - r["rank"]) if prev else 0,
                    "team_id": t["id"], "name": t["name"], "abbrev": t["abbrev"], "logo": t["logo"], "owner_name": t["owner_name"],
                    "record": f"{r['wins']}-{r['losses']}" + (f"-{r['ties']}" if r["ties"] else ""),
                    "all_play": f"{r['ap_w']}-{r['ap_l']}" + (f"-{r['ap_t']}" if r["ap_t"] else ""),
                    "ppg": _one(r["ppg"]), "last3": _one(r["last3"]), "power": _one(r["power"]), "streak": st, "notes": notes})
    return {"through_week": through, "teams": out}


# -- achievements -----------------------------------------------------------------------------------------------------------------

ACHIEVEMENTS = {
    "high_score": ("Top Score", "Highest score in the league this week"),
    "low_score": ("Basement", "Lowest score in the league this week"),
    "club_200": ("200 Club", "Scored 200 or more"),
    "club_150": ("150 Club", "Scored 150 or more"),
    "blowout": ("Blowout", "Won by 50 or more"),
    "nail_biter": ("Nail-Biter", "Won by less than 2 points"),
    "unlucky": ("Unlucky", "Lost with a top-three score of the week"),
    "lucky": ("Lucky Break", "Won with a bottom-three score of the week"),
    "upset": ("Upset", "Beat a team with at least two more wins"),
    "streak_3": ("Heating Up", "Won three in a row"),
    "streak_5": ("On Fire", "Won five in a row"),
    "streak_7": ("Unstoppable", "Won seven in a row"),
}


def achievements(conn: sqlite3.Connection, league_id: int, team_id: int | None = None) -> dict:
    """Every achievement earned in finalized weeks, newest first, plus a count per team. Weekly score awards use every
    team's score that week (byes included); game awards use regular-season games."""
    teams = _teams(conn, league_id)
    scores, games = _results(conn, league_id)
    earned: list[dict] = []

    def add(key: str, week: int, tid: int, value: float | None = None, detail: str = ""):
        title, desc = ACHIEVEMENTS[key]
        t = teams.get(tid)
        if t:
            earned.append({"key": key, "title": title, "description": desc, "week": week, "team_id": tid, "name": t["name"],
                           "abbrev": t["abbrev"], "logo": t["logo"], "owner_name": t["owner_name"],
                           "value": None if value is None else _one(value), "detail": detail})

    for w in sorted(scores):
        wk = sorted(scores[w].items(), key=lambda kv: -kv[1])
        if len(wk) < 2:
            continue
        add("high_score", w, wk[0][0], wk[0][1], f"{wk[0][1]:.1f} points")
        add("low_score", w, wk[-1][0], wk[-1][1], f"{wk[-1][1]:.1f} points")
        for tid, s in wk:
            if s >= 200:
                add("club_200", w, tid, s, f"{s:.1f} points")
            elif s >= 150:
                add("club_150", w, tid, s, f"{s:.1f} points")
    record = defaultdict(lambda: [0, 0])          # wins, losses entering the week
    streak = defaultdict(int)
    for w in sorted({g["week"] for g in games}):
        wk_scores = sorted(scores.get(w, {}).values(), reverse=True)
        top3 = wk_scores[2] if len(wk_scores) >= 3 else None
        bottom3 = wk_scores[-3] if len(wk_scores) >= 3 else None
        week_games = [g for g in games if g["week"] == w]
        for g in week_games:
            for me, opp, a, b in ((g["home_team_id"], g["away_team_id"], g["home_score"], g["away_score"]),
                                  (g["away_team_id"], g["home_team_id"], g["away_score"], g["home_score"])):
                opp_name = teams.get(opp, {}).get("name", "")
                if a > b:
                    if a - b >= 50:
                        add("blowout", w, me, a - b, f"Beat {opp_name} by {a - b:.1f}")
                    elif a - b < 2:
                        add("nail_biter", w, me, a - b, f"Beat {opp_name} by {a - b:.1f}")
                    if bottom3 is not None and a <= bottom3:
                        add("lucky", w, me, a, f"Won with {a:.1f}")
                    if record[opp][0] - record[me][0] >= 2:
                        add("upset", w, me, None, f"Beat {opp_name} ({record[opp][0]}-{record[opp][1]})")
                elif a < b and top3 is not None and a >= top3:
                    add("unlucky", w, me, a, f"Lost with {a:.1f} to {opp_name}")
        for g in week_games:                       # records and streaks move after every game of the week is judged
            for me, a, b in ((g["home_team_id"], g["home_score"], g["away_score"]), (g["away_team_id"], g["away_score"], g["home_score"])):
                if a > b:
                    record[me][0] += 1
                    streak[me] += 1
                    if streak[me] in (3, 5, 7):
                        add(f"streak_{streak[me]}", w, me, streak[me], f"{streak[me]} straight wins")
                else:
                    record[me][1] += a < b
                    streak[me] = 0
    earned.sort(key=lambda e: (-e["week"], list(ACHIEVEMENTS).index(e["key"]), e["name"]))
    counts: dict[int, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for e in earned:
        counts[e["team_id"]][e["key"]] += 1
    summary = sorted(({"team_id": tid, "name": teams[tid]["name"], "abbrev": teams[tid]["abbrev"], "logo": teams[tid]["logo"],
                       "owner_name": teams[tid]["owner_name"], "total": sum(c.values()), "by_key": dict(c)}
                      for tid, c in counts.items()), key=lambda s: (-s["total"], s["name"]))
    if team_id is not None:
        earned = [e for e in earned if e["team_id"] == team_id]
        summary = [s for s in summary if s["team_id"] == team_id]
    return {"catalog": [{"key": k, "title": v[0], "description": v[1]} for k, v in ACHIEVEMENTS.items()],
            "earned": earned, "teams": summary}


# -- draft recap --------------------------------------------------------------------------------------------------------------------


def draft_recap(conn: sqlite3.Connection, league_id: int, legacy_path: Path | None) -> dict:
    """The league's draft, pick by pick, with each player's points on fantasy rosters since. From this league's own
    draft when it had one, otherwise from the league history (league.db DRAFT transactions for this season)."""
    lg = conn.execute("SELECT season FROM leagues WHERE id = ?", (league_id,)).fetchone()
    teams = _teams(conn, league_id)
    picks: list[dict] = []
    source = None
    d = conn.execute("SELECT id, status, rounds FROM drafts WHERE league_id = ?", (league_id,)).fetchone()
    if d is not None:
        source = "draft"
        for r in conn.execute(
                """SELECT dp.pick_no, dp.round, dp.team_id, dp.player_id, dp.auto, p.name, p.position, p.nfl_team
                   FROM draft_picks dp LEFT JOIN players p ON p.id = dp.player_id
                   WHERE dp.draft_id = ? AND dp.player_id IS NOT NULL ORDER BY dp.pick_no""", (d["id"],)):
            picks.append(dict(r))
    elif legacy_path and Path(legacy_path).exists():
        by_owner = {r["legacy_owner_id"]: r["id"] for r in conn.execute(
            "SELECT id, legacy_owner_id FROM teams WHERE league_id = ? AND legacy_owner_id IS NOT NULL", (league_id,))}
        hist = sqlite3.connect(str(legacy_path))                      # read only: SELECTs below (a file: URI breaks on UNC paths)
        hist.row_factory = sqlite3.Row
        try:
            rows = hist.execute(
                """SELECT i.overall_pick, i.player_id, i.to_owner_id FROM transactions t
                   JOIN transaction_items i ON i.transaction_id = t.transaction_id
                   WHERE t.season = ? AND t.type = 'DRAFT' AND i.item_type IN ('DRAFT', 'ADD') AND i.overall_pick > 0
                   ORDER BY i.overall_pick""", (lg["season"],)).fetchall()
        except sqlite3.Error:
            rows = []
        finally:
            hist.close()
        n = max(len(teams), 1)
        for r in rows:
            tid = by_owner.get(r["to_owner_id"])
            p = conn.execute("SELECT name, position, nfl_team FROM players WHERE id = ?", (r["player_id"],)).fetchone()
            if tid is None:
                continue
            picks.append({"pick_no": r["overall_pick"], "round": (r["overall_pick"] - 1) // n + 1, "team_id": tid,
                          "player_id": r["player_id"], "auto": 0, "name": p["name"] if p else f"Player {r['player_id']}",
                          "position": p["position"] if p else None, "nfl_team": p["nfl_team"] if p else None})
        source = "history" if picks else None
    if not picks:
        return {"available": False, "season": lg["season"], "source": None, "picks": [], "teams": []}
    pts = {r["player_id"]: r["pts"] for r in conn.execute(
        "SELECT player_id, SUM(points) AS pts FROM player_week_points WHERE league_id = ? AND final = 1 GROUP BY player_id", (league_id,))}
    value_rank = {pid: i for i, pid in enumerate(sorted((p["player_id"] for p in picks), key=lambda pid: -(pts.get(pid) or 0)), 1)}
    per_team: dict[int, dict] = {}
    for p in picks:
        t = teams.get(p["team_id"], {})
        p["team"] = {"team_id": p["team_id"], "name": t.get("name"), "abbrev": t.get("abbrev"), "logo": t.get("logo"), "owner_name": t.get("owner_name")}
        p["points"] = _one(pts.get(p["player_id"]) or 0)
        p["value_rank"] = value_rank[p["player_id"]]
        p["value"] = p["pick_no"] - p["value_rank"]            # positive: outscored where he was taken
        s = per_team.setdefault(p["team_id"], {**p["team"], "points": 0.0, "value": 0, "picks": 0})
        s["points"] += p["points"]
        s["value"] += p["value"]
        s["picks"] += 1
    board = sorted(per_team.values(), key=lambda s: -s["points"])
    for i, s in enumerate(board, 1):
        s["rank"], s["points"] = i, _one(s["points"])
    return {"available": True, "season": lg["season"], "source": source, "picks": picks, "teams": board}
