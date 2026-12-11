"""Rebuild the stats.* season tables from core.*.

refresh_stats first (re)computes each season's league constants (wOBA
weights, FIP constant; run_values.compute_league_constants, D5), then deletes
and rebuilds every stats.* season row of those seasons in one transaction, so
readers see either the old or the new numbers, never a half-built season.

Rows are keyed by (season, kind, player_id). Postseason kinds join the same
season's league_constants row, which comes from regular-season games only.
"""

from __future__ import annotations

from collections import defaultdict
import logging

import psycopg

from cpbl_pipeline.constants import RESULT_COUNTING, SWING_CODES, WHIFF_CODES
from cpbl_pipeline.load import _require_idle
from cpbl_pipeline.stats.run_values import (
    InsufficientDataError,
    compute_league_constants,
)
from cpbl_pipeline.stats.zones import zone_of

log = logging.getLogger(__name__)


def _all_seasons(conn: psycopg.Connection) -> list[int]:
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("SELECT DISTINCT season FROM core.game ORDER BY season")
        return [row[0] for row in cur.fetchall()]


# Rates divide in float8 and use nullif(denominator, 0), so a zero
# denominator yields NULL instead of a division error.
_BATTING_SQL = """
INSERT INTO stats.batting_season (season, kind, player_id, g, pa, ab, r, h,
    singles, doubles, triples, hr, tb, rbi, bb, ibb, hbp, so, sh, sf, gidp,
    sb, cs, avg, obp, slg, ops, iso, babip, k_pct, bb_pct, woba)
WITH box AS (
    SELECT g.season, g.kind, b.player_id,
           count(DISTINCT b.game_id)::int AS g,
           sum(b.pa)::int AS pa, sum(b.ab)::int AS ab, sum(b.r)::int AS r,
           sum(b.h)::int AS h, sum(b.doubles)::int AS doubles,
           sum(b.triples)::int AS triples, sum(b.hr)::int AS hr,
           sum(b.rbi)::int AS rbi, sum(b.bb)::int AS bb, sum(b.ibb)::int AS ibb,
           sum(b.hbp)::int AS hbp, sum(b.so)::int AS so, sum(b.sh)::int AS sh,
           sum(b.sf)::int AS sf, sum(b.gidp)::int AS gidp, sum(b.sb)::int AS sb,
           sum(b.cs)::int AS cs
    FROM core.batting_box b
    JOIN core.game g ON g.id = b.game_id
    WHERE g.season = ANY(%(seasons)s)
    GROUP BY g.season, g.kind, b.player_id
), counted AS (
    SELECT *, h - doubles - triples - hr AS singles,
           (h - doubles - triples - hr) + 2 * doubles + 3 * triples + 4 * hr AS tb
    FROM box
), rates AS (
    SELECT c.*,
           c.h::float8 / nullif(c.ab, 0) AS avg,
           (c.h + c.bb + c.hbp)::float8 / nullif(c.ab + c.bb + c.hbp + c.sf, 0) AS obp,
           c.tb::float8 / nullif(c.ab, 0) AS slg,
           (c.h - c.hr)::float8 / nullif(c.ab - c.so - c.hr + c.sf, 0) AS babip,
           c.so::float8 / nullif(c.pa, 0) AS k_pct,
           -- The official CPBL walk rate leaves intentional walks out (bb includes
           -- ibb), checked against the official 2026 table (Task 12).
           (c.bb - c.ibb)::float8 / nullif(c.pa, 0) AS bb_pct,
           -- league_constants shares column names (hbp, hr, ...) with the
           -- counts, so every reference here is qualified.
           (lc.ubb * (c.bb - c.ibb) + lc.hbp * c.hbp + lc.single * c.singles
            + lc.double * c.doubles + lc.triple * c.triples + lc.hr * c.hr)
             / nullif(c.ab + c.bb - c.ibb + c.sf + c.hbp, 0) AS woba
    FROM counted c
    LEFT JOIN stats.league_constants lc ON lc.season = c.season
)
SELECT season, kind, player_id, g, pa, ab, r, h, singles, doubles, triples,
       hr, tb, rbi, bb, ibb, hbp, so, sh, sf, gidp, sb, cs,
       avg, obp, slg, obp + slg, slg - avg, babip, k_pct, bb_pct, woba
FROM rates
"""

_PITCHING_SQL = """
INSERT INTO stats.pitching_season (season, kind, player_id, g, ip_outs, bf,
    np, h, hr, bb, ibb, hb, so, r, er, ip, era, whip, k_pct, bb_pct,
    k_minus_bb_pct, fip, babip)
WITH box AS (
    SELECT g.season, g.kind, p.player_id,
           count(DISTINCT p.game_id)::int AS g,
           sum(p.ip_outs)::int AS ip_outs, sum(p.bf)::int AS bf,
           sum(p.np)::int AS np, sum(p.h)::int AS h, sum(p.hr)::int AS hr,
           sum(p.bb)::int AS bb, sum(p.ibb)::int AS ibb, sum(p.hb)::int AS hb,
           sum(p.so)::int AS so, sum(p.r)::int AS r, sum(p.er)::int AS er
    FROM core.pitching_box p
    JOIN core.game g ON g.id = p.game_id
    WHERE g.season = ANY(%(seasons)s)
    GROUP BY g.season, g.kind, p.player_id
), pa AS (
    -- Balls in play against the pitcher, from the PA log. A code is counted
    -- for a field when RESULT_COUNTING gives it that field; unknown codes
    -- and NULL results appear in no list, so (like counting_fields) they
    -- add to none of these.
    SELECT g.season, g.kind, p.pitcher_id AS player_id,
           count(*) FILTER (WHERE p.result = ANY(%(h_codes)s)) AS h,
           count(*) FILTER (WHERE p.result = ANY(%(hr_codes)s)) AS hr,
           count(*) FILTER (WHERE p.result = ANY(%(ab_codes)s)) AS ab,
           count(*) FILTER (WHERE p.result = ANY(%(so_codes)s)) AS so,
           count(*) FILTER (WHERE p.result = ANY(%(sf_codes)s)) AS sf
    FROM core.plate_appearance p
    JOIN core.game g ON g.id = p.game_id
    WHERE g.season = ANY(%(seasons)s) AND p.pitcher_id IS NOT NULL
    GROUP BY g.season, g.kind, p.pitcher_id
)
SELECT b.season, b.kind, b.player_id, b.g, b.ip_outs, b.bf, b.np, b.h, b.hr,
       b.bb, b.ibb, b.hb, b.so, b.r, b.er,
       b.ip_outs / 3.0::float8,
       9 * b.er / nullif(b.ip_outs / 3.0::float8, 0),
       (b.bb + b.h) / nullif(b.ip_outs / 3.0::float8, 0),
       b.so::float8 / nullif(b.bf, 0),
       -- Pitcher walk rate keeps ibb: the official pitcher table counts
       -- intentional walks here, unlike its batter table (Task 12).
       b.bb::float8 / nullif(b.bf, 0),
       (b.so - b.bb)::float8 / nullif(b.bf, 0),
       (13 * b.hr + 3 * (b.bb + b.hb) - 2 * b.so)
         / nullif(b.ip_outs / 3.0::float8, 0) + lc.fip_constant,
       (pa.h - pa.hr)::float8 / nullif(pa.ab - pa.so - pa.hr + pa.sf, 0)
FROM box b
LEFT JOIN pa USING (season, kind, player_id)
LEFT JOIN stats.league_constants lc ON lc.season = b.season
"""


_ARSENAL_SQL = """
INSERT INTO stats.pitch_arsenal (season, kind, player_id, pitch_type, pitches,
    usage_pct, avg_velo, max_velo, swings, whiffs, whiff_pct)
WITH typed AS (
    SELECT g.season, g.kind, p.pitcher_id AS player_id, p.pitch_type,
           count(*)::int AS pitches,
           avg(p.velocity)::float8 AS avg_velo,
           max(p.velocity)::float8 AS max_velo,
           count(*) FILTER (WHERE p.pitch_code = ANY(%(swing_codes)s))::int AS swings,
           count(*) FILTER (WHERE p.pitch_code = ANY(%(whiff_codes)s))::int AS whiffs
    FROM core.pitch p
    JOIN core.plate_appearance pa ON pa.id = p.pa_id
    JOIN core.game g ON g.id = pa.game_id
    WHERE g.season = ANY(%(seasons)s)
      AND p.pitcher_id IS NOT NULL AND p.pitch_type IS NOT NULL
    GROUP BY g.season, g.kind, p.pitcher_id, p.pitch_type
)
SELECT season, kind, player_id, pitch_type, pitches,
       pitches::float8 / sum(pitches) OVER (PARTITION BY season, kind, player_id),
       avg_velo, max_velo, swings, whiffs,
       whiffs::float8 / nullif(swings, 0)
FROM typed
"""


_QUALIFIED_SQL = """
INSERT INTO stats.qualified (season, kind, team_games)
WITH appearances AS (
    SELECT season, kind, away_team_id AS team_id FROM core.game
    WHERE season = ANY(%(seasons)s)
    UNION ALL
    SELECT season, kind, home_team_id FROM core.game
    WHERE season = ANY(%(seasons)s)
), per_team AS (
    SELECT season, kind, team_id, count(*) AS games
    FROM appearances
    WHERE team_id IS NOT NULL
    GROUP BY season, kind, team_id
)
-- The most games by any team: the leader's count is what the season-end
-- rule (team games x 3.1 PA, x 1 IP) refers to.
SELECT season, kind, max(games)::int
FROM per_team
GROUP BY season, kind
"""


def _rebuild_zone_split(conn: psycopg.Connection, seasons: list[int]) -> None:
    """Count pitches per zone in Python, so zone_of stays the only definition
    of the zones (no copy of its cut points in SQL).

    The pitches are streamed through a server-side cursor (one season is
    about 100k pitches) and only the per-zone counters are kept in memory.
    """
    swings = set(SWING_CODES)
    whiffs = set(WHIFF_CODES)
    # (season, kind, player_id, role, zone) -> [pitches, swings, whiffs]
    counts: dict[tuple, list[int]] = defaultdict(lambda: [0, 0, 0])
    with conn.cursor(name="zone_split_pitches") as cur:
        cur.itersize = 10_000
        cur.execute(
            """
            SELECT g.season, g.kind, p.pitcher_id, pa.batter_id,
                   p.coord_x, p.coord_y, p.pitch_code
            FROM core.pitch p
            JOIN core.plate_appearance pa ON pa.id = p.pa_id
            JOIN core.game g ON g.id = pa.game_id
            WHERE g.season = ANY(%s)
              AND p.coord_x IS NOT NULL AND p.coord_y IS NOT NULL
            """,
            (seasons,),
        )
        for season, kind, pitcher_id, batter_id, x, y, code in cur:
            zone = zone_of(x, y)
            swing, whiff = code in swings, code in whiffs
            for player_id, role in ((pitcher_id, "pitcher"), (batter_id, "batter")):
                if player_id is None:
                    continue
                c = counts[(season, kind, player_id, role, zone)]
                c[0] += 1
                c[1] += swing
                c[2] += whiff
    with conn.cursor() as cur, cur.copy(
        "COPY stats.zone_split (season, kind, player_id, role, zone,"
        " pitches, swings, whiffs) FROM STDIN"
    ) as copy:
        for key, (n, n_swings, n_whiffs) in counts.items():
            copy.write_row((*key, n, n_swings, n_whiffs))


def _codes_with(field: str) -> list[str]:
    return sorted(c for c, fields in RESULT_COUNTING.items() if field in fields)


_STATS_TABLES = (
    "stats.batting_season",
    "stats.pitching_season",
    "stats.pitch_arsenal",
    "stats.zone_split",
    "stats.qualified",
)


def refresh_stats(conn: psycopg.Connection, seasons: list[int] | None = None) -> None:
    """Rebuild every stats.* season table for `seasons` (None = all in core.game).

    League constants are computed per season first, each committed on its
    own; a season whose constants cannot be derived (InsufficientDataError,
    e.g. no regular-season games yet) is logged, its stale constants row is
    dropped, and its wOBA / FIP come out NULL. Any other error propagates.
    The rebuild itself is one transaction. Because the league constants
    commit before that transaction, a failed rebuild can leave new constants
    beside old stats until the next refresh. Requires an idle connection and
    commits its own transactions (same contract as load.py).
    """
    _require_idle(conn)
    if seasons is None:
        seasons = _all_seasons(conn)
    seasons = sorted(set(seasons))
    if not seasons:
        return

    no_constants: list[int] = []
    for season in seasons:
        try:
            compute_league_constants(conn, season)
        except InsufficientDataError as exc:
            # Only "not enough data yet"; any other error is a bug and must
            # fail the refresh instead of quietly NULLing wOBA / FIP.
            log.warning("season %d: no league constants (%s)", season, exc)
            no_constants.append(season)

    params = {
        "seasons": seasons,
        "h_codes": _codes_with("H"),
        "hr_codes": _codes_with("HR"),
        "ab_codes": _codes_with("AB"),
        "so_codes": _codes_with("SO"),
        "sf_codes": _codes_with("SF"),
        "swing_codes": sorted(SWING_CODES),
        "whiff_codes": sorted(WHIFF_CODES),
    }
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "DELETE FROM stats.league_constants WHERE season = ANY(%s)",
            (no_constants,),
        )
        for table in _STATS_TABLES:
            cur.execute(f"DELETE FROM {table} WHERE season = ANY(%s)", (seasons,))
        cur.execute(_BATTING_SQL, params)
        cur.execute(_PITCHING_SQL, params)
        cur.execute(_ARSENAL_SQL, params)
        _rebuild_zone_split(conn, seasons)
        cur.execute(_QUALIFIED_SQL, params)
