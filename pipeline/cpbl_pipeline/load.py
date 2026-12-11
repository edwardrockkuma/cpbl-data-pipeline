"""Per-game replacement loading into the core schema.

Transaction contract: `load_game` and `record_issues` REQUIRE an idle
connection (no transaction open) and raise RuntimeError otherwise. They never
commit work the caller has pending: the caller may hold an uncommitted
raw.ingested_asset row that must only become durable after the whole asset is
processed. Each call then runs in its own real transaction: psycopg 3 opens an
implicit transaction on the first statement of a non-autocommit connection, and
`conn.transaction()` inside an open transaction would only create a SAVEPOINT,
so the idle requirement is also what makes `conn.transaction()` issue a real
BEGIN, COMMIT on normal exit and ROLLBACK on any exception. Callers must commit
or roll back before calling, and after reading from the connection.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

import psycopg
from psycopg.types.json import Jsonb

from cpbl_pipeline.model import Game, Issue, TeamSide
from cpbl_pipeline.players import ResolvedIds

def _require_idle(conn: psycopg.Connection) -> None:
    if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
        raise RuntimeError(
            "connection must be idle (no open transaction); commit or roll back "
            "pending work before calling, this function never commits it for you"
        )


LoadResult = Literal["inserted", "replaced", "skipped_newer_exists"]

_SIDES = ("away", "home")


def load_game(
    conn: psycopg.Connection,
    game: Game,
    ids: ResolvedIds,
    asset_id: int,
    published_at: datetime,
) -> LoadResult:
    """Load one game atomically; an older release never overwrites a newer one.

    Equal published_at replaces (idempotent rerun); strictly newer existing
    data wins and nothing changes.
    """
    _require_idle(conn)
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, source_published_at FROM core.game"
                " WHERE season = %s AND kind = %s AND seq = %s FOR UPDATE",
                (game.season, game.kind, game.seq),
            )
            existing = cur.fetchone()
            result: LoadResult = "inserted"
            if existing is not None:
                if existing[1] > published_at:
                    return "skipped_newer_exists"
                # CASCADE removes boxes, PAs, pitches, events, runners.
                cur.execute("DELETE FROM core.game WHERE id = %s", (existing[0],))
                result = "replaced"
            game_id = _insert_game(cur, game, asset_id, published_at)
            sides = {"away": game.away, "home": game.home}
            _upsert_players(cur, game, game_id, sides)
            _insert_boxes(cur, game_id, sides)
            _insert_pas(cur, game_id, sides, ids)
    return result


def record_issues(
    conn: psycopg.Connection,
    asset_id: int,
    game_key: tuple[int, str, int] | None,
    issues: list[Issue],
) -> None:
    """Insert data quality issues in their own transaction (committed on return).
    Requires an idle connection (see module docstring).

    Deliberately independent of load_game: a rejected game produces issues but
    no load, and a skipped or failed load must not lose the issues recorded for
    it. game_key None stores NULL season/kind/seq (asset-level issue).
    """
    if not issues:
        return
    season, kind, seq = game_key if game_key is not None else (None, None, None)
    _require_idle(conn)
    with conn.transaction():
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO raw.data_quality_issue"
                " (asset_id, season, kind, seq, severity, issue_type, detail)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s)",
                [
                    (asset_id, season, kind, seq, i.severity, i.issue_type, Jsonb(i.detail))
                    for i in issues
                ],
            )


def replace_game_issues(
    conn: psycopg.Connection,
    asset_id: int,
    game_key: tuple[int, str, int],
    issues: list[Issue],
) -> None:
    """Make `issues` the only issues of this game, in one transaction.

    Issues describe the version of a game that is loaded, so when a game is
    inserted or replaced, rows left by an older asset for the same
    (season, kind, seq) are stale and are removed together with the new insert.
    Requires an idle connection (see module docstring).
    """
    _require_idle(conn)
    season, kind, seq = game_key
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM raw.data_quality_issue"
                " WHERE season = %s AND kind = %s AND seq = %s",
                game_key,
            )
            cur.executemany(
                "INSERT INTO raw.data_quality_issue"
                " (asset_id, season, kind, seq, severity, issue_type, detail)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s)",
                [
                    (asset_id, season, kind, seq, i.severity, i.issue_type, Jsonb(i.detail))
                    for i in issues
                ],
            )


def _insert_game(cur, game: Game, asset_id: int, published_at: datetime) -> int:
    cur.execute(
        "INSERT INTO core.game (season, kind, seq, date, stadium,"
        " away_team_id, away_team, home_team_id, home_team,"
        " away_line, home_line, source_asset_id, source_published_at)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
        (
            game.season, game.kind, game.seq, game.date, game.stadium,
            game.away.team_id, game.away.team, game.home.team_id, game.home.team,
            game.away.line, game.home.line, asset_id, published_at,
        ),
    )
    return cur.fetchone()[0]


def _upsert_players(cur, game: Game, game_id: int, sides: dict[str, TeamSide]) -> None:
    pairs: dict[str, str] = {}  # player_id -> name within this game
    for team in sides.values():
        for row in (*team.batting, *team.pitching):
            pairs[row.player_id] = row.name
    # name_as_of = game date. Overwrite only when this game is at least as new as
    # the stored one (or nothing is stored). A game without a date (NULL) never
    # overwrites an existing name: `NULL >= x` is NULL, so the WHERE is false.
    # NULL stored name_as_of is filled/overwritten by any dated game.
    cur.executemany(
        "INSERT INTO core.player (player_id, name, name_as_of) VALUES (%s, %s, %s)"
        " ON CONFLICT (player_id) DO UPDATE"
        " SET name = EXCLUDED.name, name_as_of = EXCLUDED.name_as_of"
        " WHERE core.player.name_as_of IS NULL"
        " OR EXCLUDED.name_as_of >= core.player.name_as_of",
        [(pid, name, game.date) for pid, name in pairs.items()],
    )
    names = {
        (row.player_id, row.name)
        for team in sides.values()
        for row in (*team.batting, *team.pitching)
    }
    # DO UPDATE only fills a NULL first_seen_game_id: replacing a game deletes
    # the old row, which sets it NULL (ON DELETE SET NULL); this re-points it.
    cur.executemany(
        "INSERT INTO core.player_name (player_id, name, first_seen_game_id)"
        " VALUES (%s, %s, %s)"
        " ON CONFLICT (player_id, name) DO UPDATE"
        " SET first_seen_game_id = EXCLUDED.first_seen_game_id"
        " WHERE core.player_name.first_seen_game_id IS NULL",
        [(pid, name, game_id) for pid, name in sorted(names)],
    )


def _insert_boxes(cur, game_id: int, sides: dict[str, TeamSide]) -> None:
    batting, pitching = [], []
    for side, team in sides.items():
        for b in team.batting:
            batting.append((
                game_id, side, b.player_id, b.order_no, b.pa, b.ab, b.r, b.h,
                b.doubles, b.triples, b.hr, b.rbi, b.bb, b.ibb, b.hbp, b.so,
                b.sh, b.sf, b.gidp, b.sb, b.cs, b.e,
            ))
        for p in team.pitching:
            pitching.append((
                game_id, side, p.player_id, p.order_no, p.ip_outs, p.np, p.bf,
                p.h, p.hr, p.bb, p.ibb, p.hb, p.so, p.r, p.er,
            ))
    cur.executemany(
        "INSERT INTO core.batting_box (game_id, side, player_id, order_no, pa, ab,"
        " r, h, doubles, triples, hr, rbi, bb, ibb, hbp, so, sh, sf, gidp, sb, cs, e)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        batting,
    )
    cur.executemany(
        "INSERT INTO core.pitching_box (game_id, side, player_id, order_no, ip_outs,"
        " np, bf, h, hr, bb, ibb, hb, so, r, er)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        pitching,
    )


def _insert_pas(cur, game_id: int, sides: dict[str, TeamSide], ids: ResolvedIds) -> None:
    """Insert PAs, then all children in batches (executemany pipelines the rows)."""
    pa_rows, pa_refs = [], []  # pa_refs[i] = (side, PA) aligned with pa_rows[i]
    for side, team in sides.items():
        for seq, pa in enumerate(team.pas):
            pa_rows.append((
                game_id, side, seq, pa.inning, pa.pa_round, pa.pa_order, pa.is_ph,
                pa.batter_name, ids.batter(side, pa.batter_name), pa.batter_hand,
                pa.pitcher_name, ids.pitcher(side, pa.pitcher_name), pa.pitcher_hand,
                pa.catcher_name, ids.fielder(side, pa.catcher_name), pa.fielder_names,
                pa.outs, pa.bases, pa.balls, pa.strikes, pa.away_score, pa.home_score,
                pa.end_outs, pa.end_bases, pa.end_away_score, pa.end_home_score,
                pa.result, pa.rbi, pa.location_code, pa.trajectory, pa.hardness,
                pa.home_we, pa.re, pa.wpa, pa.re24,
            ))
            pa_refs.append((side, pa))
    if not pa_rows:
        return
    cur.executemany(
        "INSERT INTO core.plate_appearance (game_id, side, seq_in_game, inning,"
        " pa_round, pa_order, is_ph, batter_name, batter_id, batter_hand,"
        " pitcher_name, pitcher_id, pitcher_hand, catcher_name, catcher_id,"
        " fielder_names, outs, bases, balls, strikes, away_score, home_score,"
        " end_outs, end_bases, end_away_score, end_home_score, result, rbi,"
        " location_code, trajectory, hardness, home_we, re, wpa, re24)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,"
        "%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
        pa_rows,
        returning=True,
    )
    pa_ids: list[int] = []
    while True:  # one result set per executemany row, in input order
        pa_ids.append(cur.fetchone()[0])
        if not cur.nextset():
            break

    events, pitches, runners = [], [], []
    for pa_id, (side, pa) in zip(pa_ids, pa_refs, strict=True):
        for i, ev in enumerate(pa.events):
            events.append((pa_id, i, ev.type, Jsonb(ev.detail)))
            if ev.type == "PITCH":
                name = ev.pitcher_name or pa.pitcher_name
                pitches.append((
                    pa_id, i, ev.pitch_code, ev.pitch_type, ev.velocity,
                    ev.coord_x, ev.coord_y, ev.is_strike, ev.is_ball, ev.in_play,
                    name, ids.pitcher(side, name),
                ))
            for r in ev.runners:
                runners.append((
                    pa_id, i, r.type, r.runner_name, r.is_out, r.scored,
                    r.is_rbi, r.is_er, r.er_pitcher_name,
                ))
    cur.executemany(
        "INSERT INTO core.pa_event (pa_id, seq_in_pa, type, detail) VALUES (%s,%s,%s,%s)",
        events,
    )
    cur.executemany(
        "INSERT INTO core.pitch (pa_id, seq_in_pa, pitch_code, pitch_type, velocity,"
        " coord_x, coord_y, is_strike, is_ball, in_play, pitcher_name, pitcher_id)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        pitches,
    )
    cur.executemany(
        "INSERT INTO core.runner (pa_id, event_seq_in_pa, type, runner_name, is_out,"
        " scored, is_rbi, is_er, er_pitcher_name) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        runners,
    )
