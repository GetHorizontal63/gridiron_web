"""Versioned scoring rules: resolve, edit (from a future week), schedule, cancel, history."""

from __future__ import annotations

import json
import sqlite3

from ..leagues.service import LeagueError
from . import catalog

MAX_WEEK = 22
MAX_CHANGES = 100

_RESOLVE = """
    SELECT r.stat_category, r.points FROM scoring_rules r
    WHERE r.league_id = :league AND r.effective_week = (
        SELECT MAX(effective_week) FROM scoring_rules
        WHERE league_id = r.league_id AND stat_category = r.stat_category AND effective_week <= :week)
"""


def locked_week(conn: sqlite3.Connection, league_id: int) -> int:
    row = conn.execute("SELECT locked_week FROM leagues WHERE id = ?", (league_id,)).fetchone()
    if row is None:
        raise LeagueError("league not found", 404)
    return row["locked_week"]


def rules_at(conn: sqlite3.Connection, league_id: int, week: int) -> dict[str, float]:
    """The scoring rules in force for `week`."""
    return {r["stat_category"]: r["points"] for r in conn.execute(_RESOLVE, {"league": league_id, "week": week})}


def settings(conn: sqlite3.Connection, league_id: int) -> dict:
    """Everything the settings screen needs: rules for the next editable week, and scheduled changes."""
    locked = locked_week(conn, league_id)
    editable_from = locked + 1
    current = rules_at(conn, league_id, editable_from)
    for r in catalog.RULES:          # a rule added to the catalog after the league was made scores 0 until it is set
        current.setdefault(r.key, 0.0)
    order = {r.key: i for i, r in enumerate(catalog.RULES)}  # catalog order keeps tiers in reading order
    rules = []
    for c in sorted(current, key=lambda c: order.get(c, len(order))):
        info = catalog.BY_KEY.get(c)
        rules.append({
            "category": c, "group": catalog.split(c)[0], "name": catalog.split(c)[1], "kind": catalog.kind(c),
            "points": current.get(c), "default": info.default if info else None,
            "support": info.support if info else "unsupported", "espn_stat": info.espn_stat if info else None,
            "note": info.note if info else "",
        })
    scheduled = []
    for w in [r["effective_week"] for r in conn.execute(
        "SELECT DISTINCT effective_week FROM scoring_rules WHERE league_id = ? AND effective_week > ? "
        "ORDER BY effective_week", (league_id, max(locked, 1)))]:
        before = rules_at(conn, league_id, w - 1)
        after = rules_at(conn, league_id, w)
        scheduled.append({"effective_week": w, "changes": [
            {"category": c, "from": before.get(c), "to": after[c]}
            for c in sorted(after) if before.get(c) != after[c] and _has_row(conn, league_id, c, w)]})
    return {"locked_week": locked, "editable_from_week": editable_from, "max_week": MAX_WEEK,
            "rules": rules, "scheduled": scheduled}


def _has_row(conn: sqlite3.Connection, league_id: int, category: str, week: int) -> bool:
    return conn.execute(
        "SELECT 1 FROM scoring_rules WHERE league_id = ? AND stat_category = ? AND effective_week = ?",
        (league_id, category, week)).fetchone() is not None


def apply_changes(
    conn: sqlite3.Connection, league_id: int, user_id: int, effective_week: int,
    changes: dict[str, float], note: str | None = None,
) -> dict:
    """Set rules from `effective_week` onward. Caller holds a transaction. Nothing is written if any
    change is invalid, so a partly-applied edit can't happen."""
    locked = locked_week(conn, league_id)
    if not 1 <= effective_week <= MAX_WEEK:
        raise LeagueError(f"week must be between 1 and {MAX_WEEK}", 422)
    if effective_week <= locked:
        raise LeagueError(
            f"week {effective_week} has already started; changes can take effect from week {locked + 1}", 409)
    if not changes:
        raise LeagueError("no changes given", 422)
    if len(changes) > MAX_CHANGES:
        raise LeagueError(f"at most {MAX_CHANGES} changes at once", 422)
    errors = [e for c, p in changes.items() if (e := catalog.validate_points(c, p))]
    if errors:
        raise LeagueError("; ".join(errors), 422)

    in_force = rules_at(conn, league_id, effective_week)
    diff = {}
    for category, points in changes.items():
        if category not in in_force:
            if category not in catalog.BY_KEY:
                raise LeagueError(f"this league has no rule {category!r} to change", 422)
            in_force[category] = 0.0   # newer catalog rule: absent rows score 0
        if in_force[category] != points:
            diff[category] = points
    if not diff:
        raise LeagueError("those values are already in effect", 422)

    for category, points in diff.items():
        conn.execute(
            """INSERT INTO scoring_rules (league_id, stat_category, effective_week, points) VALUES (?, ?, ?, ?)
               ON CONFLICT (league_id, stat_category, effective_week) DO UPDATE SET points = excluded.points""",
            (league_id, category, effective_week, points))
    detail = {"effective_week": effective_week, "changes": {c: [in_force[c], p] for c, p in diff.items()}}
    if note and note.strip():
        detail["note"] = note.strip()[:300]
    conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'scoring.update', ?)",
                 (league_id, user_id, json.dumps(detail)))
    return detail


def cancel_scheduled(conn: sqlite3.Connection, league_id: int, user_id: int, effective_week: int) -> int:
    """Remove a not-yet-started scheduled change set. Week 1 rows are the league's baseline and stay."""
    locked = locked_week(conn, league_id)
    if effective_week <= max(locked, 1):
        raise LeagueError("only changes scheduled for a future week can be cancelled", 409)
    removed = conn.execute("DELETE FROM scoring_rules WHERE league_id = ? AND effective_week = ?",
                           (league_id, effective_week)).rowcount
    if not removed:
        raise LeagueError("nothing is scheduled for that week", 404)
    conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'scoring.cancel', ?)",
                 (league_id, user_id, json.dumps({"effective_week": effective_week, "rules_removed": removed})))
    return removed


def history(conn: sqlite3.Connection, league_id: int, limit: int = 100) -> list[dict]:
    rows = conn.execute(
        """SELECT a.at, a.action, a.detail, u.display_name AS by FROM audit_log a
           LEFT JOIN users u ON u.id = a.user_id
           WHERE a.league_id = ? AND a.action IN ('scoring.update', 'scoring.cancel')
           ORDER BY a.id DESC LIMIT ?""", (league_id, limit))
    return [{"at": r["at"], "action": r["action"], "by": r["by"], **json.loads(r["detail"])} for r in rows]
