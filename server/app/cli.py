"""Admin commands: `python -m app.cli migrate`, `create-league`, `seed` and `import-schedule FILE`."""

from __future__ import annotations

import argparse
import json
import sys

from .config import Settings
from .db import connect, migrate
from .leagues.create import CreateError, create_league
from .leagues.seed import SeedError, seed_league
from .leagues.service import LeagueError
from .matchups import schedule_file


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="app.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate", help="create/upgrade platform.db")
    c = sub.add_parser("create-league", help="create a new league (no history) and print an invite link per team")
    c.add_argument("--name", required=True, help="league name")
    c.add_argument("--season", type=int, required=True, help="NFL season, e.g. 2026")
    c.add_argument("--teams", type=int, default=10, help="number of teams (even, default 10)")
    c.add_argument("--divisions", type=int, default=2, help="number of divisions (default 2)")
    c.add_argument("--regular-weeks", type=int, default=14, help="regular season length in weeks (default 14)")
    c.add_argument("--playoff-teams-per-division", type=int, default=2, help="playoff spots per division (default 2)")
    c.add_argument("--timezone", default=None, help="league timezone (default: GRIDIRON_TZ / TZ, else America/New_York)")
    s = sub.add_parser("seed", help="create a league from league.db history and print invite tokens")
    s.add_argument("--season", type=int, default=2026)
    s.add_argument("--name", required=True)
    s.add_argument("--commissioner", required=True, help="owner (as named in league.db) who becomes commissioner")
    s.add_argument("--regular-weeks", type=int, default=None,
                   help="regular season length (default: last season's, minus one week if there is a play-in round)")
    i = sub.add_parser("import-schedule", help="replace the weeks that haven't started with a schedule file's matchups")
    i.add_argument("file", help="schedule file (gridiron-schedule/1), e.g. the one the weekly update writes")
    i.add_argument("--league", type=int, default=None, help="league id (default: the only in-season league)")
    i.add_argument("--dry-run", action="store_true", help="show what would change, write nothing")
    r = sub.add_parser("rerank-draft", help="rebuild a draft's player rankings with the current ranking rules")
    r.add_argument("--league", type=int, required=True, help="league id")
    args = p.parse_args(argv)

    settings = Settings.from_env()
    conn = connect(settings.db_path)
    for name in migrate(conn):
        print(f"applied {name}")
    if args.cmd == "migrate":
        print(f"platform db: {settings.db_path}")
        return 0

    if args.cmd == "rerank-draft":
        from .draft.service import rerank
        from .leagues.service import LeagueError
        try:
            n = rerank(conn, args.league, settings.legacy_db_path)
        except LeagueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        print(f"league {args.league}: {n} players ranked")
        return 0

    if args.cmd == "import-schedule":
        return _import_schedule(conn, args)

    if args.cmd == "create-league":
        import os
        try:
            result = create_league(conn, name=args.name, season=args.season, teams=args.teams, divisions=args.divisions,
                                   regular_season_weeks=args.regular_weeks, playoff_auto_per_division=args.playoff_teams_per_division,
                                   invite_days=settings.invite_days,
                                   timezone=args.timezone or os.environ.get("GRIDIRON_TZ") or os.environ.get("TZ") or "America/New_York")
        except CreateError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        print(f"\nCreated league {result['league_id']}: {args.name} {args.season} ({args.teams} teams)")
        print(f"Invite links (valid {settings.invite_days} days, shown once). Put your site's address in front of each.")
        print("Open the first one yourself: it makes you the commissioner.\n")
        for inv in result["invites"]:
            print(f"  {inv['team']:<9} {inv['role']:<13} /join?token={inv['token']}")
        return 0

    try:
        result = seed_league(conn, settings.legacy_db_path, args.season, args.name, args.commissioner,
                             settings.invite_days, args.regular_weeks)
    except SeedError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"\nCreated league {result['league_id']}: {args.name} {args.season} (rosters through week {result['week']})")
    print(f"Invite links (valid {settings.invite_days} days, shown once). Append to your site's address:\n")
    for inv in result["invites"]:
        print(f"  {inv['owner']:<10} {inv['role']:<13} /join?token={inv['token']}")
    return 0


def _import_schedule(conn, args) -> int:
    try:
        with open(args.file, encoding="utf-8-sig") as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        print(f"error: can't read {args.file}: {e}", file=sys.stderr)
        return 1
    league_id = args.league
    if league_id is None:
        ids = [r["id"] for r in conn.execute("SELECT id FROM leagues WHERE status = 'in_season'")]
        if len(ids) != 1:
            print(f"error: {len(ids)} in-season leagues; pick one with --league", file=sys.stderr)
            return 1
        league_id = ids[0]
    try:
        if args.dry_run:
            r = schedule_file.preview(schedule_file.plan(conn, league_id, doc))
        else:
            r = schedule_file.apply(conn, league_id, doc, None)
    except LeagueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    verb = "would replace" if args.dry_run else "replaced"
    print(f"League {league_id}: {verb} weeks {r['weeks'][0]}-{r['weeks'][-1]} ({r['games']} games"
          + (f", {r['changed_games']} different from before" if "changed_games" in r else "") + ")")
    for line in r["skipped"]:
        print(f"  skipped {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
