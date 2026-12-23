"""Playoff brackets: storing them, resolving them against real results, and the commissioner's edits.

Resolution is recomputed from scratch (from the games, standings and team_week_scores) every time anything
changes, so a game's state is never something that can drift out of sync with its inputs.
"""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict

from ..db import transaction
from ..leagues.service import LeagueError, require_commissioner
from ..matchups.service import standings as league_standings
from ..rosters.service import LAST_WEEK
from . import formats
from . import generators as gen
from .engine import BYE, Context, GameState, resolve, validate_structure

KINDS = ("single_elim", "double_elim", "play_in", "custom")
ROLES = ("championship", "play_in", "placement", "consolation", "punishment")
SOURCE_KINDS = {"team", "division_rank", "overall_rank", "seed", "winner", "loser", "bye"}


class BracketAPIError(LeagueError):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message, status)


def _league(conn: sqlite3.Connection, league_id: int) -> sqlite3.Row:
    lg = conn.execute("SELECT * FROM leagues WHERE id = ?", (league_id,)).fetchone()
    if lg is None:
        raise LeagueError("league not found", 404)
    return lg


# -- loading ------------------------------------------------------------------------------------------------------


def _row_to_game(r: sqlite3.Row) -> dict:
    return {"key": r["key"], "bracket": r["bracket_key"], "round": r["round"], "round_name": r["round_name"],
            "slot": r["slot"], "weeks": json.loads(r["weeks"]), "a": json.loads(r["a_source"]),
            "b": json.loads(r["b_source"]), "only_if": json.loads(r["only_if"]) if r["only_if"] else None,
            "manual_winner_id": r["manual_winner_id"], "status": r["status"]}


def load_games(conn: sqlite3.Connection, league_id: int) -> list[dict]:
    rows = conn.execute(
        """SELECT g.*, b.key AS bracket_key FROM bracket_games g JOIN brackets b ON b.id = g.bracket_id
           WHERE g.league_id = ? ORDER BY b.position, b.id, g.round, g.slot, g.id""", (league_id,))
    return [_row_to_game(r) for r in rows]


def build_context(conn: sqlite3.Connection, league_id: int, *, projected: bool = False,
                  live: dict[tuple[int, int], float] | None = None) -> Context:
    """What is known right now. Division/overall ranks only count once the regular season is over, unless
    `projected` (the GUI's preview) asks to use the standings as they stand today. `live` adds in-progress scores
    for the current week without marking that week final."""
    lg = _league(conn, league_id)
    st = league_standings(conn, league_id)
    ctx = Context(finalized_week=lg["finalized_week"])
    if st["final"] or projected:
        seeded = formats.context(st["divisions"], st["overall"])
        ctx.division_rank, ctx.overall_rank, ctx.groups = seeded.division_rank, seeded.overall_rank, seeded.groups
    for r in conn.execute("SELECT team_id, week, score FROM team_week_scores WHERE league_id = ?", (league_id,)):
        ctx.week_score[(r["team_id"], r["week"])] = r["score"]
    if live:
        ctx.week_score.update(live)
    return ctx


def _states_for(conn: sqlite3.Connection, league_id: int, ctx: Context) -> tuple[list[dict], dict[str, GameState]]:
    games = load_games(conn, league_id)
    manual = {g["key"]: g["manual_winner_id"] for g in games if g["manual_winner_id"]}
    return games, resolve(games, ctx, manual)


def refresh(conn: sqlite3.Connection, league_id: int) -> int:
    """Recompute every bracket game from real results and store the outcome. Returns games whose state changed."""
    ctx = build_context(conn, league_id)
    games, states = _states_for(conn, league_id, ctx)
    changed = 0
    for g in games:
        s = states[g["key"]]
        team = lambda v: v if isinstance(v, int) else None
        new = (team(s.a), team(s.b), int(s.a == BYE), int(s.b == BYE), s.a_score, s.b_score,
               team(s.winner), team(s.loser), s.status)
        cur = conn.execute(
            "SELECT a_team_id, b_team_id, a_is_bye, b_is_bye, a_score, b_score, winner_team_id, loser_team_id, status "
            "FROM bracket_games WHERE league_id = ? AND key = ?", (league_id, g["key"])).fetchone()
        if tuple(cur) != new:
            conn.execute(
                """UPDATE bracket_games SET a_team_id = ?, b_team_id = ?, a_is_bye = ?, b_is_bye = ?, a_score = ?,
                   b_score = ?, winner_team_id = ?, loser_team_id = ?, status = ? WHERE league_id = ? AND key = ?""",
                (*new, league_id, g["key"]))
            changed += 1
    return changed


# -- validating and creating --------------------------------------------------------------------------------------


def _validate_source(conn: sqlite3.Connection, league_id: int, src: object, where: str) -> None:
    if not isinstance(src, dict) or src.get("kind") not in SOURCE_KINDS:
        raise BracketAPIError(f"{where}: unknown entrant source {src!r}")
    kind = src["kind"]
    if kind == "team":
        if not conn.execute("SELECT 1 FROM teams WHERE id = ? AND league_id = ?", (src.get("team_id"), league_id)).fetchone():
            raise BracketAPIError(f"{where}: team {src.get('team_id')} is not in this league")
    elif kind == "division_rank":
        if not conn.execute("SELECT 1 FROM divisions WHERE id = ? AND league_id = ?", (src.get("division_id"), league_id)).fetchone():
            raise BracketAPIError(f"{where}: division {src.get('division_id')} is not in this league")
        if not isinstance(src.get("rank"), int) or src["rank"] < 1:
            raise BracketAPIError(f"{where}: rank must be a positive whole number")
    elif kind == "overall_rank":
        if not isinstance(src.get("rank"), int) or src["rank"] < 1:
            raise BracketAPIError(f"{where}: rank must be a positive whole number")
    elif kind == "seed":
        if src.get("group") not in ("winners", "others"):
            raise BracketAPIError(f"{where}: a seed comes from the division winners or the others")
        if not isinstance(src.get("rank"), int) or src["rank"] < 1:
            raise BracketAPIError(f"{where}: rank must be a positive whole number")
    elif kind in ("winner", "loser") and not isinstance(src.get("game"), str):
        raise BracketAPIError(f"{where}: {kind} needs a game key")


def _validate_weeks(lg: sqlite3.Row, game: dict, *, must_be_unstarted: bool = True) -> None:
    weeks = game["weeks"]
    if not isinstance(weeks, list) or not weeks or any(not isinstance(w, int) or isinstance(w, bool) for w in weeks):
        raise BracketAPIError(f"{game['key']}: weeks must be a list of whole numbers")
    if weeks != sorted(set(weeks)):
        raise BracketAPIError(f"{game['key']}: weeks must be increasing with no repeats")
    if weeks[0] <= lg["regular_season_weeks"]:
        raise BracketAPIError(f"{game['key']}: playoff games must be after the {lg['regular_season_weeks']}-week regular season")
    if weeks[-1] > LAST_WEEK:
        raise BracketAPIError(f"{game['key']}: the season ends after week {LAST_WEEK}")
    if must_be_unstarted and weeks[0] <= lg["locked_week"]:
        raise BracketAPIError(f"{game['key']}: week {weeks[0]} has already started", 409)


def _validate_games(conn: sqlite3.Connection, lg: sqlite3.Row, games: list[dict], all_games: list[dict],
                    *, new_only: bool) -> None:
    for g in games:
        for side in ("a", "b"):
            _validate_source(conn, lg["id"], g[side], f"{g['key']}.{side}")
        _validate_weeks(lg, g, must_be_unstarted=new_only)
    problems = validate_structure(all_games)
    if problems:
        raise BracketAPIError("; ".join(problems))


def build_template(template: dict) -> list[dict]:
    """Turn a template request into games. Raises BracketAPIError for a bad request."""
    kind, prefix = template.get("type"), template.get("key")
    try:
        if kind == "single_elim":
            return gen.single_elimination(prefix, template["entrants"], template["weeks_by_round"],
                                          bool(template.get("third_place")), template.get("third_place_weeks"))
        if kind == "double_elim":
            return gen.double_elimination(prefix, template["entrants"], template["winners_weeks"],
                                          template["losers_weeks"], template["final_weeks"],
                                          bool(template.get("reset", True)), template.get("reset_weeks"))
        if kind == "play_in":
            return gen.play_in(prefix, template["pairs"])
    except KeyError as e:
        raise BracketAPIError(f"template is missing {e.args[0]!r}") from e
    except gen.BracketError as e:
        raise BracketAPIError(str(e)) from e
    raise BracketAPIError("template type must be single_elim, double_elim or play_in")


def _insert(conn: sqlite3.Connection, league_id: int, key: str, name: str, kind: str, games: list[dict],
            role: str | None = None) -> None:
    pos = conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM brackets WHERE league_id = ?", (league_id,)).fetchone()[0]
    role = role or ("play_in" if kind == "play_in" else "championship")
    bracket_id = conn.execute("INSERT INTO brackets (league_id, key, name, kind, position, role) VALUES (?, ?, ?, ?, ?, ?)",
                              (league_id, key, name, kind, pos, role)).lastrowid
    for g in games:
        conn.execute(
            """INSERT INTO bracket_games (league_id, bracket_id, key, round, round_name, slot, weeks, a_source, b_source, only_if)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (league_id, bracket_id, g["key"], g["round"], g["round_name"], g["slot"], json.dumps(g["weeks"]),
             json.dumps(g["a"]), json.dumps(g["b"]), json.dumps(g["only_if"]) if g.get("only_if") else None))


def create_bracket(conn: sqlite3.Connection, league_id: int, user_id: int, key: str, name: str, kind: str,
                   games: list[dict]) -> dict:
    """Create a bracket from a list of games (from a template, or hand-written for a `custom` bracket)."""
    require_commissioner(conn, league_id, user_id)
    if kind not in KINDS:
        raise BracketAPIError(f"kind must be one of {', '.join(KINDS)}")
    if not key or not key.replace("_", "").replace("-", "").isalnum():
        raise BracketAPIError("bracket key must be letters, digits, '-' or '_'")
    if not name.strip():
        raise BracketAPIError("bracket needs a name")
    with transaction(conn):
        lg = _league(conn, league_id)
        if conn.execute("SELECT 1 FROM brackets WHERE league_id = ? AND key = ?", (league_id, key)).fetchone():
            raise BracketAPIError(f"a bracket with key {key!r} already exists", 409)
        existing = load_games(conn, league_id)
        clash = {g["key"] for g in games} & {g["key"] for g in existing}
        if clash:
            raise BracketAPIError(f"game keys already in use: {sorted(clash)}", 409)
        _validate_games(conn, lg, games, existing + games, new_only=True)
        _insert(conn, league_id, key, name.strip(), kind, games)
        refresh(conn, league_id)
        conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'bracket.create', ?)",
                     (league_id, user_id, json.dumps({"key": key, "kind": kind, "games": len(games)})))
    return {"key": key, "games": len(games)}


def delete_bracket(conn: sqlite3.Connection, league_id: int, user_id: int, key: str) -> None:
    require_commissioner(conn, league_id, user_id)
    with transaction(conn):
        lg = _league(conn, league_id)
        row = conn.execute("SELECT id FROM brackets WHERE league_id = ? AND key = ?", (league_id, key)).fetchone()
        if row is None:
            raise LeagueError("bracket not found", 404)
        games = [g for g in load_games(conn, league_id) if g["bracket"] == key]
        mine = {g["key"] for g in games}
        if any(min(g["weeks"]) <= lg["locked_week"] or g["status"] in ("final", "bye") for g in games):
            raise BracketAPIError("games in this bracket have already been played; it can't be deleted", 409)
        used = sorted({g["key"] for g in load_games(conn, league_id) if g["bracket"] != key
                       for side in ("a", "b") if g[side].get("game") in mine})
        if used:
            raise BracketAPIError(f"other games depend on this bracket's results: {used}", 409)
        conn.execute("DELETE FROM brackets WHERE id = ?", (row["id"],))
        conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'bracket.delete', ?)",
                     (league_id, user_id, key))


# -- editing one game ------------------------------------------------------------------------------------------------


def update_game(conn: sqlite3.Connection, league_id: int, user_id: int, game_key: str, changes: dict) -> dict:
    """Commissioner edit of one game's weeks and/or entrant sources (`{"weeks": [...], "a": {...}, "b": {...}}`).
    Only games that are still open and whose weeks haven't started can change."""
    require_commissioner(conn, league_id, user_id)
    allowed = {"weeks", "a", "b", "round_name"}
    if not changes or set(changes) - allowed:
        raise BracketAPIError(f"changeable fields: {', '.join(sorted(allowed))}")
    with transaction(conn):
        lg = _league(conn, league_id)
        games = load_games(conn, league_id)
        game = next((g for g in games if g["key"] == game_key), None)
        if game is None:
            raise LeagueError("game not found", 404)
        if game["status"] in ("final", "bye") or min(game["weeks"]) <= lg["locked_week"]:
            raise BracketAPIError("this game has started or finished, so its setup can't change", 409)
        edited = {**game, **{k: v for k, v in changes.items() if k in ("weeks", "a", "b", "round_name")}}
        _validate_games(conn, lg, [edited], [edited if g["key"] == game_key else g for g in games], new_only=True)
        conn.execute("UPDATE bracket_games SET weeks = ?, a_source = ?, b_source = ?, round_name = ? "
                     "WHERE league_id = ? AND key = ?",
                     (json.dumps(edited["weeks"]), json.dumps(edited["a"]), json.dumps(edited["b"]),
                      edited["round_name"], league_id, game_key))
        refresh(conn, league_id)
        conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'bracket.game.update', ?)",
                     (league_id, user_id, json.dumps({"game": game_key, "changes": changes})))
    return {"game": game_key}


def set_winner(conn: sqlite3.Connection, league_id: int, user_id: int, game_key: str, team_id: int | None) -> dict:
    """Commissioner override: decide a game by hand (e.g. a scoring dispute), or clear the override with None."""
    require_commissioner(conn, league_id, user_id)
    with transaction(conn):
        row = conn.execute("SELECT status, a_team_id, b_team_id FROM bracket_games WHERE league_id = ? AND key = ?",
                           (league_id, game_key)).fetchone()
        if row is None:
            raise LeagueError("game not found", 404)
        if team_id is not None:
            if row["a_team_id"] is None or row["b_team_id"] is None:
                raise BracketAPIError("both teams must be known before a winner can be set", 409)
            if team_id not in (row["a_team_id"], row["b_team_id"]):
                raise BracketAPIError("the winner must be one of the two teams in this game")
        conn.execute("UPDATE bracket_games SET manual_winner_id = ? WHERE league_id = ? AND key = ?",
                     (team_id, league_id, game_key))
        refresh(conn, league_id)
        conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'bracket.winner.set', ?)",
                     (league_id, user_id, json.dumps({"game": game_key, "team_id": team_id})))
    return {"game": game_key, "manual_winner": team_id}


# -- the league's 2026 playoff layout (a starting point the commissioner edits) --------------------------------------


def preset_2026(conn: sqlite3.Connection, league_id: int, weeks: dict | None = None) -> list[dict]:
    """The 2026 format from league.db: per division the top 2 go straight to the championship bracket, ranks 3-6 play
    a play-in (3 v 6, 4 v 5), play-in winners join the championship bracket and play-in losers plus ranks 7-8 go to
    the Gulag. Weeks and seeding are draft defaults: everything is editable afterwards."""
    lg = _league(conn, league_id)
    divs = [r["id"] for r in conn.execute("SELECT id FROM divisions WHERE league_id = ? ORDER BY id", (league_id,))]
    if len(divs) != 2:
        raise BracketAPIError("the 2026 preset needs exactly two divisions")
    auto, playin = lg["playoff_auto_per_division"], lg["playoff_playin_per_division"]
    if (auto, playin) != (2, 4):
        raise BracketAPIError("the 2026 preset expects 2 automatic qualifiers and 4 play-in teams per division")
    r = lg["regular_season_weeks"]  # play-in the week after the regular season, then one round a week (finals can be widened)
    if r + 4 > LAST_WEEK and not weeks:
        raise BracketAPIError(f"a {r}-week season leaves no room for the default layout before week {LAST_WEEK}; "
                              "shorten the season or pass the weeks explicitly")
    w = {"playin": [r + 1], "championship": [[r + 2], [r + 3], [r + 4]], "gulag": [[r + 2], [r + 3], [r + 4]], **(weeks or {})}
    A, B = divs
    pairs = []
    for div in (A, B):
        for hi, lo in ((3, 6), (4, 5)):
            pairs.append({"a": gen.division_rank(div, hi), "b": gen.division_rank(div, lo), "weeks": w["playin"],
                          "name": f"Play-in (division {div}: {hi} v {lo})"})
    playin_games = gen.play_in("playin", pairs)
    pk = [g["key"] for g in playin_games]  # A 3v6, A 4v5, B 3v6, B 4v5
    champ = gen.single_elimination("champ", [
        gen.division_rank(A, 1), gen.division_rank(B, 1), gen.division_rank(A, 2), gen.division_rank(B, 2),
        gen.winner(pk[0]), gen.winner(pk[2]), gen.winner(pk[1]), gen.winner(pk[3])], w["championship"])
    gulag = gen.single_elimination("gulag", [
        gen.loser(pk[0]), gen.loser(pk[2]), gen.loser(pk[1]), gen.loser(pk[3]),
        gen.division_rank(A, 7), gen.division_rank(B, 7), gen.division_rank(A, 8), gen.division_rank(B, 8)], w["gulag"])
    return [("playin", "Play-In", "play_in", playin_games), ("champ", "Championship", "single_elim", champ),
            ("gulag", "Gulag", "single_elim", gulag)]


def apply_preset_2026(conn: sqlite3.Connection, league_id: int, user_id: int, weeks: dict | None = None) -> dict:
    require_commissioner(conn, league_id, user_id)
    with transaction(conn):
        lg = _league(conn, league_id)
        layout = preset_2026(conn, league_id, weeks)
        existing = load_games(conn, league_id)
        taken = {g["bracket"] for g in existing} & {k for k, *_ in layout}
        if taken:
            raise BracketAPIError(f"brackets already exist: {sorted(taken)}", 409)
        every = list(existing)
        for key, name, kind, games in layout:
            every += games
        for _, _, _, games in layout:
            _validate_games(conn, lg, games, every, new_only=True)
        for key, name, kind, games in layout:
            _insert(conn, league_id, key, name, kind, games)
        refresh(conn, league_id)
        conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'bracket.preset', '2026')",
                     (league_id, user_id))
    return {"brackets": [k for k, *_ in layout], "draft": True}


# -- the view ----------------------------------------------------------------------------------------------------------


def _describe(src: dict, division_names: dict[int, str], game_names: dict[str, str]) -> str:
    kind = src["kind"]
    if kind == "team":
        return "Team"
    if kind == "bye":
        return "Bye"
    if kind == "division_rank":
        return f"#{src['rank']} in {division_names.get(src['division_id'], 'division')}"
    if kind == "overall_rank":
        return f"#{src['rank']} overall"
    if kind == "seed":
        return f"Division winner #{src['rank']}" if src["group"] == "winners" else f"Wild card #{src['rank']}"
    verb = "Winner" if kind == "winner" else "Loser"
    return f"{verb} of {game_names.get(src['game'], src['game'])}"


def _game_labels(games: list[dict], bracket_names: dict[str, str]) -> dict[str, str]:
    """Human names for games, as short as stays unambiguous: "Final", "Quarterfinals 3" (siblings share a name),
    "Championship Final" (two brackets both have one)."""
    siblings = defaultdict(int)
    for g in games:
        siblings[(g["bracket"], g["round"], g["round_name"])] += 1
    names = {g["key"]: (f"{g['round_name']} {g['slot']}" if siblings[(g["bracket"], g["round"], g["round_name"])] > 1
                        else g["round_name"]) for g in games}
    seen = defaultdict(set)
    for g in games:
        seen[names[g["key"]]].add(g["bracket"])
    return {g["key"]: (f"{bracket_names[g['bracket']]} {names[g['key']]}" if len(seen[names[g["key"]]]) > 1 else names[g["key"]])
            for g in games}


def view(conn: sqlite3.Connection, league_id: int, *, projected: bool = False,
         live: dict[tuple[int, int], float] | None = None, layout: list[tuple] | None = None) -> dict:
    """Every bracket with each game's resolved teams, scores and status. `projected` seeds from today's standings and
    `live` folds in the current week's in-progress scores; neither changes anything stored. With no brackets stored
    (or with `layout` given), it shows the league's playoff format as a preview, seeded from today's standings."""
    lg = _league(conn, league_id)
    st = league_standings(conn, league_id)
    fmt = effective_format(conn, league_id)
    preview = layout is not None
    if not preview and not conn.execute("SELECT 1 FROM brackets WHERE league_id = ?", (league_id,)).fetchone():
        try:
            layout, preview = layout_for(conn, league_id, fmt), True
        except formats.FormatError as e:
            return {"brackets": [], "projected": True, "preview": True, "problem": str(e), "format": fmt,
                    "regular_season_final": st["final"], "current_week": lg["current_week"], "finalized_week": lg["finalized_week"]}
    ctx = build_context(conn, league_id, projected=projected or preview, live=live)
    if preview:
        games = [{**g, "bracket": key, "manual_winner_id": None, "status": "pending"} for key, _, _, _, gs in layout for g in gs]
        states = resolve(games, ctx, {})
        meta = [{"key": key, "name": name, "kind": kind, "role": role} for key, name, kind, role, _ in layout]
    else:
        games, states = _states_for(conn, league_id, ctx)
        meta = [dict(r) for r in conn.execute("SELECT key, name, kind, role FROM brackets WHERE league_id = ? ORDER BY position, id",
                                              (league_id,))]
    teams = {r["team_id"]: dict(r) for r in conn.execute(
        "SELECT id AS team_id, name, abbrev, logo, owner_name FROM teams WHERE league_id = ?", (league_id,))}
    division_names = {d["division_id"]: d["name"] for d in st["divisions"]}
    brackets = {r["key"]: {**r, "rounds": defaultdict(list)} for r in meta}
    game_names = _game_labels(games, {k: b["name"] for k, b in brackets.items()})
    for g in games:
        s = states[g["key"]]

        def side(name):
            v = getattr(s, name)
            src = g[name]
            base = {"source": src, "label": _describe(src, division_names, game_names),
                    "score": getattr(s, name + "_score")}
            if v == BYE:
                return {**base, "bye": True}
            return {**base, "team": teams.get(v) if isinstance(v, int) else None}

        brackets[g["bracket"]]["rounds"][g["round"]].append({
            "key": g["key"], "slot": g["slot"], "round_name": g["round_name"], "weeks": g["weeks"],
            "status": s.status, "a": side("a"), "b": side("b"),
            "winner_team_id": s.winner if isinstance(s.winner, int) else None,
            "tie_broken": s.tie_broken, "manual_winner_id": g["manual_winner_id"], "only_if": g["only_if"]})
    out = []
    for b in brackets.values():
        rounds = [{"round": r, "name": games_[0]["round_name"], "games": games_} for r, games_ in sorted(b["rounds"].items())]
        out.append({**{k: b[k] for k in ("key", "name", "kind", "role")}, "rounds": rounds,
                    "advance": "loser" if b["role"] == "punishment" else "winner", "result": _result(b, rounds, teams)})
    return {"brackets": out, "projected": projected or preview, "preview": preview, "format": fmt,
            "format_name": next((f["name"] for f in formats.FORMATS if f["key"] == fmt.get("format")), ""),
            "regular_season_final": st["final"], "current_week": lg["current_week"], "finalized_week": lg["finalized_week"]}


def _result(b: dict, rounds: list[dict], teams: dict) -> dict | None:
    """Who the bracket crowned: the champion, or for a punishment bracket the team that finished last."""
    if b["role"] not in ("championship", "consolation", "punishment") or not rounds:
        return None
    last = [g for r in rounds for g in r["games"] if g["status"] != "void"]
    final = max(last, key=lambda g: (min(g["weeks"]), g["key"].endswith("gf2"))) if last else None
    if final is None or final["status"] not in ("final", "bye"):
        return {"label": "Last place" if b["role"] == "punishment" else "Champion", "team": None}
    if b["role"] == "punishment":
        sides = [final["a"].get("team"), final["b"].get("team")]
        loser = next((t for t in sides if t and t["team_id"] != final["winner_team_id"]), None)
        return {"label": "Last place", "team": loser}
    return {"label": "Champion", "team": teams.get(final["winner_team_id"])}


# -- playoff formats ----------------------------------------------------------------------------------------------------


def effective_format(conn: sqlite3.Connection, league_id: int) -> dict:
    """The commissioner's saved format, or the one the league's older playoff settings describe."""
    lg = _league(conn, league_id)
    if lg["playoff_format"]:
        return json.loads(lg["playoff_format"])
    n = conn.execute("SELECT COUNT(*) FROM teams WHERE league_id = ?", (league_id,)).fetchone()[0]
    d = conn.execute("SELECT COUNT(*) FROM divisions WHERE league_id = ?", (league_id,)).fetchone()[0]
    return formats.default(n, d, lg["playoff_auto_per_division"], lg["playoff_playin_per_division"])


def layout_for(conn: sqlite3.Connection, league_id: int, fmt: dict | None = None) -> list[tuple]:
    lg = _league(conn, league_id)
    divs = [r["id"] for r in conn.execute(
        "SELECT DISTINCT d.id FROM divisions d JOIN teams t ON t.division_id = d.id WHERE d.league_id = ? ORDER BY d.id", (league_id,))]
    n = conn.execute("SELECT COUNT(*) FROM teams WHERE league_id = ?", (league_id,)).fetchone()[0]
    f = formats.normalize(fmt if fmt is not None else effective_format(conn, league_id), n, len(divs))
    return formats.layout(f, divs, n, lg["regular_season_weeks"])


def formats_info(conn: sqlite3.Connection, league_id: int) -> dict:
    lg = _league(conn, league_id)
    fmt = effective_format(conn, league_id)
    try:
        layout_for(conn, league_id, fmt)
        problem = None
    except formats.FormatError as e:
        problem = str(e)
    started = bool(conn.execute("SELECT 1 FROM bracket_games WHERE league_id = ? AND status IN ('final', 'bye')", (league_id,)).fetchone()) \
        or lg["locked_week"] > lg["regular_season_weeks"]
    return {"format": fmt, "saved": bool(lg["playoff_format"]), "problem": problem, "started": started,
            "formats": formats.FORMATS, "regular_season_weeks": lg["regular_season_weeks"], "last_week": formats.LAST_WEEK,
            "teams": conn.execute("SELECT COUNT(*) FROM teams WHERE league_id = ?", (league_id,)).fetchone()[0],
            "divisions": conn.execute("SELECT COUNT(DISTINCT division_id) FROM teams WHERE league_id = ?", (league_id,)).fetchone()[0]}


def _materialize(conn: sqlite3.Connection, league_id: int, layout: list[tuple]) -> None:
    conn.execute("DELETE FROM brackets WHERE league_id = ?", (league_id,))
    for key, name, kind, role, games in layout:
        _insert(conn, league_id, key, name, kind, games, role)
    refresh(conn, league_id)


def save_format(conn: sqlite3.Connection, league_id: int, user_id: int, fmt: dict) -> dict:
    """Commissioner: choose the playoff format. Its brackets replace the stored ones, until the playoffs start."""
    require_commissioner(conn, league_id, user_id)
    with transaction(conn):
        lg = _league(conn, league_id)
        info = formats_info(conn, league_id)
        if info["started"]:
            raise BracketAPIError("the playoffs have started, so the format can't change now", 409)
        n, d = info["teams"], info["divisions"]
        try:
            f = formats.normalize(fmt, n, d)
            layout = layout_for(conn, league_id, f)
        except formats.FormatError as e:
            raise BracketAPIError(str(e)) from e
        if min(w for *_, gs in layout for g in gs for w in g["weeks"]) <= lg["locked_week"]:
            raise BracketAPIError("the first playoff week has already started", 409)
        conn.execute("UPDATE leagues SET playoff_format = ? WHERE id = ?", (json.dumps(f), league_id))
        _materialize(conn, league_id, layout)
        conn.execute("INSERT INTO audit_log (league_id, user_id, action, detail) VALUES (?, ?, 'bracket.format', ?)",
                     (league_id, user_id, json.dumps(f)))
    return {"format": f, "brackets": [k for k, *_ in layout]}


def materialize_saved(conn: sqlite3.Connection, league_id: int) -> bool:
    """Rebuild the brackets of a saved format (after the divisions or the season length change). Caller holds the
    transaction. A format that no longer fits leaves no brackets: the playoff screens then say why."""
    lg = _league(conn, league_id)
    if not lg["playoff_format"]:
        return False
    conn.execute("DELETE FROM brackets WHERE league_id = ?", (league_id,))
    try:
        _materialize(conn, league_id, layout_for(conn, league_id))
    except formats.FormatError:
        return False
    return True


def ensure_brackets(conn: sqlite3.Connection, league_id: int) -> bool:
    """Once the regular season is final, a league with no brackets gets its format's, so the playoffs can be played."""
    lg = _league(conn, league_id)
    if lg["finalized_week"] < lg["regular_season_weeks"]:
        return False
    if conn.execute("SELECT 1 FROM brackets WHERE league_id = ?", (league_id,)).fetchone():
        return False
    try:
        layout = layout_for(conn, league_id)
    except formats.FormatError:
        return False
    with transaction(conn):
        _materialize(conn, league_id, layout)
    return True
