"""Run expectancy, wOBA linear weights and the FIP constant for one season.

Decision D5: weights are derived from the CPBL run environment itself instead
of borrowing MLB's. Only regular-season games (core.game.kind = 'regular')
are used; postseason stats reuse the same season's regular-season constants.

States are the upstream "before the last pitch" fields (outs, bases) and the
"after the PA" fields (end_outs, end_bases); bases is a bitmask
(1st = 1, 2nd = 2, 3rd = 4).
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from dataclasses import asdict, dataclass

import psycopg
from psycopg.types.json import Jsonb

from cpbl_pipeline.constants import RESULT_COUNTING
from cpbl_pipeline.load import _require_idle

State = tuple[int, int]  # (outs 0-2, bases 0-7)


class InsufficientDataError(ValueError):
    """The season has too little data to derive league constants (no PA for
    some wOBA event, or no innings pitched). Raised only by those guards, so
    callers can tell "not enough data yet" apart from a bug."""

# Half-innings that can be cut short by a walk-off: the home half from the
# 9th inning on ends the moment the winning run scores, so the runs that
# "would have scored" in the rest of the inning are never observed.
_WALKOFF_INNING = 9


def _codes(has: str, lacks: tuple[str, ...] = ()) -> frozenset[str]:
    """Result codes whose counting fields include `has` and none of `lacks`."""
    return frozenset(
        code for code, fields in RESULT_COUNTING.items()
        if has in fields and not fields & set(lacks)
    )


# wOBA events, classified by the same counting table the box reconciliation
# uses (constants.RESULT_COUNTING), so a code list lives in one place:
# uBB -> {uBB}, HBP -> {HBP}, 1B -> {1B}, 2B -> {2B}, 3B -> {3B}, HR -> {HR, IHR}.
_EVENT_CODES: dict[str, frozenset[str]] = {
    "ubb": _codes("BB", ("IBB",)),
    "hbp": _codes("HBP"),
    "single": _codes("H", ("2B", "3B", "HR")),
    "double": _codes("2B"),
    "triple": _codes("3B"),
    "hr": _codes("HR"),
}
# The "out" baseline of step 4 (D5). Not derivable from the counting table:
# FC, E and GIDP_E also add AB without a hit but are not plain outs.
_OUT_CODES = frozenset({"SO", "GO", "FO", "GIDP", "DP", "TP"})


@dataclass(frozen=True)
class _Pa:
    id: int
    side: str
    inning: int
    outs: int
    bases: int
    end_outs: int | None
    end_bases: int | None
    score_before: int
    score_after: int | None
    half_final: int
    result: str | None
    upstream_re24: float | None


def _load_pas(conn: psycopg.Connection, season: int) -> list[_Pa]:
    """Regular-season PAs with batting-team scores and the half-inning final.

    The half-inning final is max(end score) over the half-inning. Scores of
    the batting team never decrease within a half-inning, so this equals the
    end score of its last PA while tolerating a NULL end score on that row.
    PAs without a complete pre-PA state are dropped: they have no state to
    be counted in.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            WITH scored AS (
                SELECT p.id, p.game_id, p.side, p.inning, p.outs, p.bases,
                       p.end_outs, p.end_bases, p.result, p.re24::float8 AS re24,
                       p.seq_in_game,
                       CASE p.side WHEN 'away' THEN p.away_score
                                   ELSE p.home_score END AS score_before,
                       CASE p.side WHEN 'away' THEN p.end_away_score
                                   ELSE p.end_home_score END AS score_after
                FROM core.plate_appearance p
                JOIN core.game g ON g.id = p.game_id
                WHERE g.season = %s AND g.kind = 'regular'
            ), pa AS (
                -- The window runs here, before rows are dropped below, so the
                -- final score sees every PA of the half-inning.
                SELECT *, max(score_after) OVER (
                           PARTITION BY game_id, side, inning) AS half_final
                FROM scored
            )
            SELECT id, side, inning, outs, bases, end_outs, end_bases,
                   score_before, score_after, half_final, result, re24
            FROM pa
            WHERE outs IS NOT NULL AND bases IS NOT NULL
              AND inning IS NOT NULL AND score_before IS NOT NULL
            ORDER BY game_id, seq_in_game
            """,
            (season,),
        )
        rows = cur.fetchall()
    return [_Pa(*row) for row in rows if row[9] is not None]


def _re_matrix(pas: list[_Pa]) -> dict[State, float]:
    """RE(outs, bases) = mean of (half-inning final - score before the PA).

    Sample: every PA except IGNORE. An empty result ('') stays in: it is an
    unfinished PA (a runner made the third out), but its pre-PA base-out
    state really occurred, and so did the runs that followed it.
    A state no PA started from is left out of the matrix rather than set to 0.
    """
    sums: dict[State, float] = defaultdict(float)
    counts: dict[State, int] = defaultdict(int)
    for pa in pas:
        if pa.result == "IGNORE":
            continue
        if pa.side == "home" and pa.inning >= _WALKOFF_INNING:
            continue
        state = (pa.outs, pa.bases)
        sums[state] += pa.half_final - pa.score_before
        counts[state] += 1
    return {s: sums[s] / counts[s] for s in sorted(counts)}


def run_expectancy(conn: psycopg.Connection, season: int) -> dict[State, float]:
    """Run expectancy matrix of a season's regular-season games."""
    with conn.transaction():
        return _re_matrix(_load_pas(conn, season))


@dataclass(frozen=True)
class RunValues:
    """Run value per PA id, plus how many PAs had no value (see _run_values)."""

    values: dict[int, float]
    skipped: int


def _run_values(pas: list[_Pa], re: dict[State, float]) -> RunValues:
    """RE24 per PA: RE(end) - RE(start) + runs scored on the PA.

    RE(end) is 0 when the PA ends the half-inning (end_outs = 3). IGNORE and
    '' (codes that count toward nothing in RESULT_COUNTING) get no value.

    Missing data: when RE has no entry for the start or end state (no PA in
    the sample started from it, e.g. a state only reached in a walk-off half)
    or the end fields are NULL, the PA is skipped and counted in `skipped`
    instead of guessing a value or failing the whole season.
    """
    values: dict[int, float] = {}
    skipped = 0
    for pa in pas:
        if pa.result is not None and RESULT_COUNTING.get(pa.result) == frozenset():
            continue
        if pa.end_outs is None or pa.score_after is None:
            skipped += 1
            continue
        start = re.get((pa.outs, pa.bases))
        end_bases = pa.end_bases
        if pa.result in _EVENT_CODES["hr"]:
            # Upstream data error: every HR has end_bases = 1, yet the next PA
            # of the same half-inning always starts with bases = 0 (dev db
            # 2023-2026: 1,373 HRs, all end_bases = 1; all 1,357 followed by
            # another PA start empty). A home run clears the bases, so the
            # correction lives here; core.plate_appearance keeps upstream's
            # value as loaded.
            end_bases = 0
        end = 0.0 if pa.end_outs >= 3 else re.get((pa.end_outs, end_bases))
        if start is None or end is None:
            skipped += 1
            continue
        values[pa.id] = end - start + (pa.score_after - pa.score_before)
    return RunValues(values, skipped)


def pa_run_values(conn: psycopg.Connection, season: int) -> RunValues:
    """Run value (our RE24) of every regular-season PA of a season."""
    with conn.transaction():
        pas = _load_pas(conn, season)
    return _run_values(pas, _re_matrix(pas))


@dataclass(frozen=True)
class WobaWeights:
    """Final (OBP-scaled) wOBA weights; lg_woba equals the league OBP."""

    season: int
    ubb: float
    hbp: float
    single: float
    double: float
    triple: float
    hr: float
    scale: float
    lg_woba: float


def _batting_totals(conn: psycopg.Connection, season: int) -> dict[str, int]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT coalesce(sum(b.ab), 0), coalesce(sum(b.h), 0),
                   coalesce(sum(b.doubles), 0), coalesce(sum(b.triples), 0),
                   coalesce(sum(b.hr), 0), coalesce(sum(b.bb), 0),
                   coalesce(sum(b.ibb), 0), coalesce(sum(b.hbp), 0),
                   coalesce(sum(b.sf), 0)
            FROM core.batting_box b
            JOIN core.game g ON g.id = b.game_id
            WHERE g.season = %s AND g.kind = 'regular'
            """,
            (season,),
        )
        row = cur.fetchone()
    keys = ("ab", "h", "doubles", "triples", "hr", "bb", "ibb", "hbp", "sf")
    return dict(zip(keys, (int(v) for v in row)))


def _weights(
    season: int, pas: list[_Pa], rv: RunValues, box: dict[str, int]
) -> WobaWeights:
    """Steps 4-6 of D5: event run values -> unscaled weights -> OBP scale."""
    by_id = {pa.id: pa for pa in pas}
    sums: dict[str, float] = defaultdict(float)
    counts: dict[str, int] = defaultdict(int)
    for pa_id, value in rv.values.items():
        result = by_id[pa_id].result
        for event, codes in _EVENT_CODES.items():
            if result in codes:
                sums[event] += value
                counts[event] += 1
        if result in _OUT_CODES:
            sums["out"] += value
            counts["out"] += 1
    # An event with no PA has no run value at all; any weight we made up for
    # it would silently feed every wOBA, so refuse instead.
    missing = [e for e in (*_EVENT_CODES, "out") if counts[e] == 0]
    if missing:
        raise InsufficientDataError(f"season {season}: no plate appearances for {missing}")
    rv_out = sums["out"] / counts["out"]
    unscaled = {e: sums[e] / counts[e] - rv_out for e in _EVENT_CODES}

    n = {
        "ubb": box["bb"] - box["ibb"],
        "hbp": box["hbp"],
        "single": box["h"] - box["doubles"] - box["triples"] - box["hr"],
        "double": box["doubles"],
        "triple": box["triples"],
        "hr": box["hr"],
    }
    lg_obp = (box["h"] + box["bb"] + box["hbp"]) / (
        box["ab"] + box["bb"] + box["hbp"] + box["sf"]
    )
    woba_denominator = box["ab"] + box["bb"] - box["ibb"] + box["sf"] + box["hbp"]
    lg_woba_unscaled = sum(unscaled[e] * n[e] for e in n) / woba_denominator
    scale = lg_obp / lg_woba_unscaled
    final = {e: w * scale for e, w in unscaled.items()}
    return WobaWeights(season=season, scale=scale, lg_woba=lg_obp, **final)


def linear_weights(conn: psycopg.Connection, season: int) -> WobaWeights:
    """wOBA weights derived from the season's own run environment (D5)."""
    with conn.transaction():
        pas = _load_pas(conn, season)
        box = _batting_totals(conn, season)
    return _weights(season, pas, _run_values(pas, _re_matrix(pas)), box)


def _fip_constant(conn: psycopg.Connection, season: int) -> float:
    """C = lgERA - (13 HR + 3 (BB + HB) - 2 SO) / IP, from pitching box sums.

    BB is the box value, which includes IBB, as D5 specifies. (FanGraphs'
    FIP uses BB - IBB; the constant absorbs the difference at league level,
    but a pitcher with many IBB gets a slightly higher FIP than theirs.)
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT coalesce(sum(p.ip_outs), 0), coalesce(sum(p.er), 0),
                   coalesce(sum(p.hr), 0), coalesce(sum(p.bb), 0),
                   coalesce(sum(p.hb), 0), coalesce(sum(p.so), 0)
            FROM core.pitching_box p
            JOIN core.game g ON g.id = p.game_id
            WHERE g.season = %s AND g.kind = 'regular'
            """,
            (season,),
        )
        ip_outs, er, hr, bb, hb, so = (int(v) for v in cur.fetchone())
    if ip_outs == 0:
        raise InsufficientDataError(f"season {season}: no innings pitched")
    ip = ip_outs / 3
    lg_era = 9 * er / ip
    return lg_era - (13 * hr + 3 * (bb + hb) - 2 * so) / ip


def fip_constant(conn: psycopg.Connection, season: int) -> float:
    """FIP constant that makes the league FIP equal the league ERA."""
    with conn.transaction():
        return _fip_constant(conn, season)


@dataclass(frozen=True)
class Re24Comparison:
    """Our per-PA RE24 against upstream's, over PAs where both exist.

    mean_abs_diff and corr are NaN when they are undefined (no PAs compared,
    or one side is constant). skipped_missing_state is how many PAs had no run
    value of ours at all (see _run_values).
    """

    season: int
    pa_count: int
    ours_sum: float
    upstream_sum: float
    mean_abs_diff: float
    corr: float
    skipped_missing_state: int = 0


def _compare(season: int, pas: list[_Pa], rv: RunValues) -> Re24Comparison:
    pairs = [
        (rv.values[pa.id], pa.upstream_re24)
        for pa in pas
        if pa.id in rv.values and pa.upstream_re24 is not None
    ]
    ours = [o for o, _ in pairs]
    theirs = [u for _, u in pairs]
    mean_abs_diff = (
        sum(abs(o - u) for o, u in pairs) / len(pairs) if pairs else math.nan
    )
    try:
        corr = statistics.correlation(ours, theirs)
    except statistics.StatisticsError:  # fewer than 2 points or constant input
        corr = math.nan
    return Re24Comparison(
        season=season,
        pa_count=len(pairs),
        ours_sum=sum(ours),
        upstream_sum=sum(theirs),
        mean_abs_diff=mean_abs_diff,
        corr=corr,
        skipped_missing_state=rv.skipped,
    )


def compare_re24_with_upstream(
    conn: psycopg.Connection, season: int
) -> Re24Comparison:
    """Cross-check our RE24 with upstream's and record it as one warning issue.

    Agreement is not expected (upstream's algorithm is unpublished); the issue
    is a record of how far apart the two are. It replaces the season's previous
    re24_vs_upstream issue, so reruns do not pile up rows. Requires an idle
    connection and commits its own transaction (same contract as load.py).
    """
    _require_idle(conn)
    with conn.transaction():
        pas = _load_pas(conn, season)
        result = _compare(season, pas, _run_values(pas, _re_matrix(pas)))
        # JSON has no NaN: undefined statistics are stored as null.
        detail = {
            k: (None if isinstance(v, float) and math.isnan(v) else v)
            for k, v in asdict(result).items()
        }
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM raw.data_quality_issue"
                " WHERE issue_type = 're24_vs_upstream'"
                " AND season = %s AND kind = 'regular'",
                (season,),
            )
            cur.execute(
                "INSERT INTO raw.data_quality_issue"
                " (asset_id, season, kind, seq, severity, issue_type, detail)"
                " VALUES (NULL, %s, 'regular', NULL, 'warning',"
                " 're24_vs_upstream', %s)",
                (season, Jsonb(detail)),
            )
    return result


def compute_league_constants(conn: psycopg.Connection, season: int) -> None:
    """Compute the season's RE matrix, wOBA weights and FIP constant and upsert
    its stats.league_constants row. Requires an idle connection and commits its
    own transaction (same contract as load.py).
    """
    _require_idle(conn)
    with conn.transaction():
        pas = _load_pas(conn, season)
        re = _re_matrix(pas)
        weights = _weights(
            season, pas, _run_values(pas, re), _batting_totals(conn, season)
        )
        fip = _fip_constant(conn, season)
        re_json = {f"{outs},{bases}": value for (outs, bases), value in re.items()}
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO stats.league_constants (season, ubb, hbp, single,
                    double, triple, hr, scale, lg_woba, fip_constant, re_matrix)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (season) DO UPDATE SET
                    ubb = EXCLUDED.ubb, hbp = EXCLUDED.hbp,
                    single = EXCLUDED.single, double = EXCLUDED.double,
                    triple = EXCLUDED.triple, hr = EXCLUDED.hr,
                    scale = EXCLUDED.scale, lg_woba = EXCLUDED.lg_woba,
                    fip_constant = EXCLUDED.fip_constant,
                    re_matrix = EXCLUDED.re_matrix, computed_at = now()
                """,
                (season, weights.ubb, weights.hbp, weights.single, weights.double,
                 weights.triple, weights.hr, weights.scale, weights.lg_woba,
                 fip, Jsonb(re_json)),
            )
