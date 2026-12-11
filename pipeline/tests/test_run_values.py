"""Tests for run expectancy, wOBA linear weights and the FIP constant.

Every fixture is a handful of hand-written half-innings inserted straight into
core.*, small enough that each expected value can be worked out on paper. A
half-inning is written as rows of
    (outs, bases, result, end_outs, end_bases, runs_scored_on_this_pa)
and the helper turns them into cumulative batting-team scores.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from cpbl_pipeline.stats.run_values import (
    InsufficientDataError,
    compute_league_constants,
    compare_re24_with_upstream,
    fip_constant,
    linear_weights,
    pa_run_values,
    run_expectancy,
)

SEASON = 2026
PUBLISHED = datetime(2026, 11, 1, tzinfo=timezone.utc)


def _game(conn, seq: int, kind: str = "regular", season: int = SEASON) -> int:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO core.game (season, kind, seq, source_published_at)"
            " VALUES (%s, %s, %s, %s) RETURNING id",
            (season, kind, seq, PUBLISHED),
        )
        game_id = cur.fetchone()[0]
    conn.commit()
    return game_id


def _batting(conn, game_id: int, side: str, **counts) -> None:
    """One team-total batting_box row (box sums do not care about players)."""
    cols = ", ".join(counts)
    marks = ", ".join(["%s"] * len(counts))
    with conn.cursor() as cur:
        cur.execute(
            f"INSERT INTO core.batting_box (game_id, side, player_id, {cols})"
            f" VALUES (%s, %s, 'team', {marks})",
            (game_id, side, *counts.values()),
        )
    conn.commit()


def _half(conn, game_id: int, side: str, inning: int, rows, start_score: int = 0,
          re24=None) -> list[int]:
    """Insert one half-inning; returns the PA ids in order.

    re24, when given, is the upstream RE24 per row (None stores NULL).
    """
    ids = []
    score = start_score
    with conn.cursor() as cur:
        cur.execute(
            "SELECT coalesce(max(seq_in_game), 0) FROM core.plate_appearance"
            " WHERE game_id = %s",
            (game_id,),
        )
        seq = cur.fetchone()[0]
        for i, (outs, bases, result, end_outs, end_bases, runs) in enumerate(rows):
            seq += 1
            before, after = score, score + runs
            away, home = (before, 0) if side == "away" else (0, before)
            end_away, end_home = (after, 0) if side == "away" else (0, after)
            cur.execute(
                "INSERT INTO core.plate_appearance (game_id, side, seq_in_game,"
                " inning, outs, bases, away_score, home_score, end_outs, end_bases,"
                " end_away_score, end_home_score, result, re24)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
                " RETURNING id",
                (game_id, side, seq, inning, outs, bases, away, home, end_outs,
                 end_bases, end_away, end_home, result,
                 None if re24 is None else re24[i]),
            )
            ids.append(cur.fetchone()[0])
            score = after
    conn.commit()
    return ids


def _re_fixture(conn) -> dict[str, list[int]]:
    """Three half-innings that start at (0 outs, empty) and add 0, 1, 2 runs.

    RE by hand (rest of half-inning runs = final - score before the PA):
      (0,0): H1 0, H2 1, H3 2           -> 3/3 = 1.0
      (0,1): H2 1-1 = 0, H3 2-0 = 2      -> 2/2 = 1.0
      (2,0): H1 0, H2 1-1 = 0            -> 0.0
      (0,2): H2 1 -> 1.0   (0,3): H3 2 -> 2.0   (0,6): H3 2-1 -> 1.0
      (1,0): H1 0 -> 0.0   (1,4): H3 2-2 -> 0.0  (2,4): H3 0.0
    """
    g = _game(conn, 1)
    h1 = _half(conn, g, "away", 1, [
        (0, 0, "GO", 1, 0, 0),
        (1, 0, "GO", 2, 0, 0),
        (2, 0, "GO", 3, 0, 0),
    ])
    h2 = _half(conn, g, "home", 1, [
        (0, 0, "2B", 0, 2, 0),
        (0, 2, "1B", 0, 1, 1),
        (0, 1, "GIDP", 2, 0, 0),
        (2, 0, "SO", 3, 0, 0),
    ])
    h3 = _half(conn, g, "away", 2, [
        (0, 0, "1B", 0, 1, 0),
        (0, 1, "1B", 0, 3, 0),
        (0, 3, "2B", 0, 6, 1),
        (0, 6, "GO", 1, 4, 1),
        (1, 4, "SO", 2, 4, 0),
        (2, 4, "FO", 3, 4, 0),
    ])
    return {"g": [g], "h1": h1, "h2": h2, "h3": h3}


def test_run_expectancy_known_values(db):
    _re_fixture(db)
    re = run_expectancy(db, SEASON)
    assert re[(0, 0)] == pytest.approx(1.0, abs=1e-12)
    assert re[(0, 1)] == pytest.approx(1.0, abs=1e-12)
    assert re[(0, 3)] == pytest.approx(2.0, abs=1e-12)
    assert re[(0, 6)] == pytest.approx(1.0, abs=1e-12)
    assert re[(2, 0)] == pytest.approx(0.0, abs=1e-12)
    assert (1, 1) not in re  # no PA started there: state left out, not 0


def test_three_out_end_state_is_zero(db):
    # H1 scores with two outs, so RE(2,0) > 0:
    #   RE(2,0): H1 1-0 = 1, H1 1-1 = 0, H2 0  -> 1/3
    # The inning-ending PA from (2,0): RE(3 outs) = 0, no runs
    #   run value = 0 - 1/3 + 0 = -1/3   (a lookup of "(3,0)" would find nothing)
    g = _game(db, 1)
    h1 = _half(db, g, "away", 1, [
        (0, 0, "SO", 1, 0, 0),
        (1, 0, "SO", 2, 0, 0),
        (2, 0, "HR", 2, 0, 1),
        (2, 0, "GO", 3, 0, 0),
    ])
    _half(db, g, "away", 2, [
        (0, 0, "GO", 1, 0, 0),
        (1, 0, "GO", 2, 0, 0),
        (2, 0, "GO", 3, 0, 0),
    ])
    rv = pa_run_values(db, SEASON)
    assert rv.values[h1[3]] == pytest.approx(-1 / 3, abs=1e-12)
    assert rv.values[h1[2]] == pytest.approx(1.0, abs=1e-12)  # 1/3 - 1/3 + 1
    assert rv.skipped == 0


def test_walkoff_half_innings_excluded(db):
    # _re_fixture plus a home 9th that ends on a walk-off grand slam (4 runs).
    # Counted, it would move RE(0,0) to (0+1+2+4)/4 = 1.75 and RE(0,1) to
    # (0+2+4)/3 = 2.0; excluded, both stay 1.0 and (0,7) never enters RE.
    ids = _re_fixture(db)
    walkoff = _half(db, ids["g"][0], "home", 9, [
        (0, 0, "1B", 0, 1, 0),
        (0, 1, "1B", 0, 3, 0),
        (0, 3, "uBB", 0, 7, 0),
        (0, 7, "HR", 0, 0, 4),
    ], start_score=1)
    re = run_expectancy(db, SEASON)
    assert re[(0, 0)] == pytest.approx(1.0, abs=1e-12)
    assert re[(0, 1)] == pytest.approx(1.0, abs=1e-12)
    assert (0, 7) not in re

    # Walk-off PAs still get run values when both states are known; the two
    # that touch (0,7) are skipped and counted instead of crashing.
    rv = pa_run_values(db, SEASON)
    assert rv.values[walkoff[0]] == pytest.approx(0.0, abs=1e-12)  # 1.0 - 1.0
    assert rv.values[walkoff[1]] == pytest.approx(1.0, abs=1e-12)  # 2.0 - 1.0
    assert walkoff[2] not in rv.values and walkoff[3] not in rv.values
    assert rv.skipped == 2


def test_unfinished_pa_counts_for_re_but_ignore_does_not(db):
    # '' = PA cut short when a runner makes the 3rd out (caught stealing here):
    # its pre-PA state (2,1) really occurred, so RE(2,1) exists (= 0 - 0 = 0),
    # but the PA itself gets no run value (D10). IGNORE counts nowhere, so its
    # made-up state (0,7) never enters RE.
    g = _game(db, 1)
    pa = _half(db, g, "away", 1, [
        (0, 7, "IGNORE", 0, 7, 0),
        (0, 0, "SO", 1, 0, 0),
        (1, 0, "1B", 1, 1, 0),
        (1, 1, "SO", 2, 1, 0),
        (2, 1, "", 3, 0, 0),
    ])
    re = run_expectancy(db, SEASON)
    assert re[(2, 1)] == pytest.approx(0.0, abs=1e-12)
    assert (0, 7) not in re

    rv = pa_run_values(db, SEASON)
    assert pa[0] not in rv.values  # IGNORE
    assert pa[4] not in rv.values  # ''
    assert rv.values[pa[3]] == pytest.approx(0.0, abs=1e-12)  # RE(2,1) - RE(1,1)
    assert rv.skipped == 0


def _weights_fixture(conn) -> None:
    """Six half-innings covering every wOBA event, plus box rows that match.

    Half-innings (F = runs in the half):
      A F=2: uBB (0,0)->(0,1); HR (0,1)->(0,0) +2; SO (0,0)->(1,0);
             GO (1,0)->(2,0); FO (2,0)->3
      B F=2: HBP (0,0)->(0,1); 2B (0,1)->(0,2) +1; 1B (0,2)->(0,1) +1;
             GIDP (0,1)->(2,0); FO (2,0)->3
      C F=0: 1B (0,0)->(0,1); GIDP (0,1)->(2,0); SO (2,0)->3
      D F=1: 2B (0,0)->(0,2); 1B (0,2)->(0,1) +1; GIDP (0,1)->(2,0); FO (2,0)->3
      E F=2: 3B (0,0)->(0,4); SF (0,4)->(1,0) +1; HR (1,0)->(1,0) +1;
             SO (1,0)->(2,0); GO (2,0)->3
      F F=1: HR (0,0)->(0,0) +1; SO (0,0)->(1,0); GO (1,0)->(2,0);
             IBB (2,0)->(2,1); FO (2,1)->3
    RE (mean of F - runs before the PA):
      (0,0): A 2, A 0, B 2, C 0, D 1, E 2, F 1, F 0 -> 8/8 = 1
      (0,1): A 2, B 2, B 0, C 0, D 0 -> 4/5      (0,2): B 1, D 1 -> 1
      (0,4): E 2 -> 2     (1,0): A 0, E 1, E 0, F 0 -> 1/4
      (2,0) and (2,1): all 0 -> 0
    A challenge (postseason) game is added that would change every number if
    it were counted.
    """
    g1, g2 = _game(conn, 1), _game(conn, 2)
    _half(conn, g1, "away", 1, [
        (0, 0, "uBB", 0, 1, 0), (0, 1, "HR", 0, 0, 2), (0, 0, "SO", 1, 0, 0),
        (1, 0, "GO", 2, 0, 0), (2, 0, "FO", 3, 0, 0),
    ])
    _half(conn, g1, "home", 1, [
        (0, 0, "HBP", 0, 1, 0), (0, 1, "2B", 0, 2, 1), (0, 2, "1B", 0, 1, 1),
        (0, 1, "GIDP", 2, 0, 0), (2, 0, "FO", 3, 0, 0),
    ])
    _half(conn, g1, "away", 2, [
        (0, 0, "1B", 0, 1, 0), (0, 1, "GIDP", 2, 0, 0), (2, 0, "SO", 3, 0, 0),
    ], start_score=2)
    _half(conn, g2, "away", 1, [
        (0, 0, "2B", 0, 2, 0), (0, 2, "1B", 0, 1, 1), (0, 1, "GIDP", 2, 0, 0),
        (2, 0, "FO", 3, 0, 0),
    ])
    _half(conn, g2, "home", 1, [
        (0, 0, "3B", 0, 4, 0), (0, 4, "SF", 1, 0, 1), (1, 0, "HR", 1, 0, 1),
        (1, 0, "SO", 2, 0, 0), (2, 0, "GO", 3, 0, 0),
    ])
    _half(conn, g2, "away", 2, [
        (0, 0, "HR", 0, 0, 1), (0, 0, "SO", 1, 0, 0), (1, 0, "GO", 2, 0, 0),
        (2, 0, "IBB", 2, 1, 0), (2, 1, "FO", 3, 0, 0),
    ], start_score=1)
    _batting(conn, g1, "away", ab=7, h=2, hr=1, bb=1)
    _batting(conn, g1, "home", ab=4, h=2, doubles=1, hbp=1)
    _batting(conn, g2, "away", ab=8, h=3, doubles=1, hr=1, bb=1, ibb=1)
    _batting(conn, g2, "home", ab=4, h=2, triples=1, hr=1, sf=1)

    post = _game(conn, 1, kind="challenge")
    _half(conn, post, "away", 1, [
        (0, 0, "HR", 0, 0, 1), (0, 0, "HR", 0, 0, 1), (0, 0, "uBB", 0, 1, 0),
        (0, 1, "TP", 3, 0, 0),
    ])
    _batting(conn, post, "away", ab=3, h=2, hr=2, bb=1)


# Hand arithmetic for _weights_fixture (RE values in its docstring):
#   run values  uBB, HBP: 4/5 - 1 = -1/5
#               1B: C -1/5, B 4/5 - 1 + 1 = 4/5, D 4/5   -> mean 7/15
#               2B: B 1 - 4/5 + 1 = 6/5, D 1 - 1 = 0     -> mean 3/5
#               3B: 2 - 1 = 1
#               HR: A 1 - 4/5 + 2 = 11/5, E 1, F 1        -> mean 7/5
#   outs (14): SO (0,0)->(1,0) -3/4 x2; GO/SO (1,0)->(2,0) -1/4 x3;
#              GIDP (0,1)->(2,0) -4/5 x3; six 2-out outs 0
#              sum -93/20 -> rv_out = -93/280
#   unscaled w = rv - rv_out: uBB 37/280, 1B 671/840, 2B 261/280,
#              3B 373/280, HR 97/56
#   box: AB 23, H 9, 2B 2, 3B 1, HR 3, BB 2 (IBB 1), HBP 1, SF 1
#   lgOBP = (9+2+1)/(23+2+1+1) = 4/9
#   n: uBB 1, HBP 1, 1B 9-2-1-3 = 3, 2B 2, 3B 1, HR 3; denominator
#      23 + 2 - 1 + 1 + 1 = 26
#   unscaled lg wOBA = (2*37/280 + 3*671/840 + 2*261/280 + 373/280
#                       + 3*97/56) / 26 = 619/1456
#   scale = (4/9) / (619/1456) = 5824/5571
#   final: uBB 37/280 * scale = 3848/27855, HR 97/56 * scale = 10088/5571
TIGHT = 1e-12


def test_linear_weights_scaled_to_obp(db):
    _weights_fixture(db)
    w = linear_weights(db, SEASON)
    assert w.season == SEASON
    assert w.lg_woba == pytest.approx(4 / 9, abs=1e-9)
    assert w.hr > w.triple > w.double > w.single > w.ubb
    # Scaling makes the league's own wOBA equal its OBP.
    league = (w.ubb * 1 + w.hbp * 1 + w.single * 3 + w.double * 2
              + w.triple * 1 + w.hr * 3) / 26
    assert league == pytest.approx(4 / 9, abs=1e-9)


def test_linear_weights_exact_values(db):
    _weights_fixture(db)
    w = linear_weights(db, SEASON)
    scale = 5824 / 5571
    assert w.scale == pytest.approx(scale, abs=TIGHT)
    # unscaled = final / scale
    assert w.ubb / scale == pytest.approx(37 / 280, abs=TIGHT)
    assert w.hr / scale == pytest.approx(97 / 56, abs=TIGHT)
    assert w.single / scale == pytest.approx(671 / 840, abs=TIGHT)
    assert w.ubb == pytest.approx(3848 / 27855, abs=TIGHT)
    assert w.hbp == pytest.approx(3848 / 27855, abs=TIGHT)
    assert w.double == pytest.approx(3016 / 3095, abs=TIGHT)
    assert w.triple == pytest.approx(38792 / 27855, abs=TIGHT)
    assert w.hr == pytest.approx(10088 / 5571, abs=TIGHT)


def _pitching(conn, game_id: int, side: str, player: str, **counts) -> None:
    cols = ", ".join(counts)
    marks = ", ".join(["%s"] * len(counts))
    with conn.cursor() as cur:
        cur.execute(
            f"INSERT INTO core.pitching_box (game_id, side, player_id, {cols})"
            f" VALUES (%s, %s, %s, {marks})",
            (game_id, side, player, *counts.values()),
        )
    conn.commit()


def _fip_fixture(conn, first_seq: int = 1) -> None:
    """League totals: 54 outs (IP 18), ER 8, HR 2, BB 6 (1 of them IBB), HB 1, SO 12.

    lgERA = 9 * 8 / 18 = 4
    C = 4 - (13*2 + 3*(6+1) - 2*12) / 18 = 4 - 23/18 = 49/18
    The challenge game would move both if it were counted.
    """
    g1 = _game(conn, first_seq)
    _pitching(conn, g1, "away", "p1", ip_outs=27, er=5, hr=1, bb=4, ibb=1, hb=0, so=5)
    _pitching(conn, g1, "home", "p2", ip_outs=20, er=1, hr=0, bb=1, hb=1, so=4)
    _pitching(conn, g1, "home", "p3", ip_outs=7, er=2, hr=1, bb=1, hb=0, so=3)
    post = _game(conn, first_seq, kind="challenge")
    _pitching(conn, post, "away", "p1", ip_outs=27, er=9, hr=4, bb=0, so=0)


def test_fip_constant_exact_value(db):
    _fip_fixture(db)
    assert fip_constant(db, SEASON) == pytest.approx(49 / 18, abs=TIGHT)


def test_fip_constant_makes_league_fip_equal_era(db):
    _fip_fixture(db)
    c = fip_constant(db, SEASON)
    ip = 54 / 3
    league_fip = (13 * 2 + 3 * (6 + 1) - 2 * 12) / ip + c
    league_era = 9 * 8 / ip
    assert league_fip == pytest.approx(league_era, abs=TIGHT)


def _set_upstream_re24(conn, values: dict[int, float | None]) -> None:
    with conn.cursor() as cur:
        for pa_id, value in values.items():
            cur.execute(
                "UPDATE core.plate_appearance SET re24 = %s WHERE id = %s",
                (value, pa_id),
            )
    conn.commit()


def _re24_issues(conn) -> list[tuple]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT asset_id, season, kind, seq, severity, detail"
            " FROM raw.data_quality_issue WHERE issue_type = 're24_vs_upstream'"
        )
        rows = cur.fetchall()
    conn.commit()
    return rows


def test_re24_comparison_recorded(db):
    # Our run values on _re_fixture, by hand from its RE docstring:
    #   H1: GO (0,0)->(1,0) 0-1 = -1; GO 0-0 = 0; GO -> 3 outs 0
    #   H2: 2B 1-1 = 0; 1B (0,2)->(0,1)+1 1-1+1 = 1; GIDP 0-1 = -1; SO 0
    #   H3: 1B 1-1 = 0; 1B (0,1)->(0,3) 2-1 = 1; 2B 1-2+1 = 0;
    #       GO (0,6)->(1,4)+1 0-1+1 = 0; SO 0; FO 0
    # Upstream is set to the same numbers, except the last PA left NULL
    # (skipped, so 12 PAs are compared).
    ids = _re_fixture(db)
    ours = dict(zip(ids["h1"] + ids["h2"] + ids["h3"],
                    [-1, 0, 0, 0, 1, -1, 0, 0, 1, 0, 0, 0, 0]))
    upstream: dict[int, float | None] = dict(ours)
    upstream[ids["h3"][5]] = None
    _set_upstream_re24(db, upstream)

    cmp = compare_re24_with_upstream(db, SEASON)
    assert cmp.season == SEASON
    assert cmp.pa_count == 12
    assert cmp.mean_abs_diff == pytest.approx(0.0, abs=TIGHT)
    assert cmp.ours_sum == pytest.approx(0.0, abs=TIGHT)
    assert cmp.upstream_sum == pytest.approx(0.0, abs=TIGHT)
    assert cmp.corr == pytest.approx(1.0, abs=TIGHT)

    [(asset_id, season, kind, seq, severity, detail)] = _re24_issues(db)
    assert (asset_id, season, kind, seq, severity) == (None, SEASON, "regular", None, "warning")
    assert detail["pa_count"] == 12
    assert detail["mean_abs_diff"] == pytest.approx(0.0, abs=TIGHT)


def test_re24_comparison_rerun_replaces_issue(db):
    ids = _re_fixture(db)
    ours = dict(zip(ids["h1"] + ids["h2"] + ids["h3"],
                    [-1, 0, 0, 0, 1, -1, 0, 0, 1, 0, 0, 0, 0]))
    _set_upstream_re24(db, ours)
    compare_re24_with_upstream(db, SEASON)

    # Upstream disagrees on one PA by 0.5: mean |diff| = 0.5 / 13
    _set_upstream_re24(db, {ids["h1"][0]: -0.5})
    cmp = compare_re24_with_upstream(db, SEASON)
    assert cmp.pa_count == 13
    assert cmp.upstream_sum == pytest.approx(0.5, abs=TIGHT)
    assert cmp.mean_abs_diff == pytest.approx(0.5 / 13, abs=TIGHT)

    [(_, _, _, _, _, detail)] = _re24_issues(db)  # replaced, not duplicated
    assert detail["mean_abs_diff"] == pytest.approx(0.5 / 13, abs=TIGHT)


def test_compute_league_constants_upserts_one_row(db):
    _weights_fixture(db)
    _fip_fixture(db, first_seq=10)  # pitching only: no PAs, no batting rows
    compute_league_constants(db, SEASON)
    compute_league_constants(db, SEASON)  # rerun updates, never duplicates

    with db.cursor() as cur:
        cur.execute(
            "SELECT season, ubb, hbp, single, double, triple, hr, scale, lg_woba,"
            " fip_constant, re_matrix FROM stats.league_constants"
        )
        rows = cur.fetchall()
    db.commit()
    assert len(rows) == 1
    season, ubb, hbp, single, double, triple, hr, scale, lg_woba, fip, re = rows[0]
    assert season == SEASON
    # Same hand-computed numbers as the weights / FIP tests above.
    assert ubb == pytest.approx(3848 / 27855, abs=TIGHT)
    assert hbp == pytest.approx(3848 / 27855, abs=TIGHT)
    assert single == pytest.approx(69784 / 83565, abs=TIGHT)
    assert double == pytest.approx(3016 / 3095, abs=TIGHT)
    assert triple == pytest.approx(38792 / 27855, abs=TIGHT)
    assert hr == pytest.approx(10088 / 5571, abs=TIGHT)
    assert scale == pytest.approx(5824 / 5571, abs=TIGHT)
    assert lg_woba == pytest.approx(4 / 9, abs=TIGHT)
    assert fip == pytest.approx(49 / 18, abs=TIGHT)
    assert re == pytest.approx({
        "0,0": 1.0, "0,1": 0.8, "0,2": 1.0, "0,4": 2.0,
        "1,0": 0.25, "2,0": 0.0, "2,1": 0.0,
    }, abs=TIGHT)


def test_home_run_leaves_bases_empty_despite_upstream_end_bases(db):
    # Upstream records end_bases = 1 after every HR (real data: all HRs; the
    # next PA always starts with bases = 0). The fixture copies that defect.
    #   RE(0,0): H1 2, H1 2-2 = 0, H2 0 -> 2/3     RE(0,1): H1 2, H2 0 -> 1
    #   HR from (0,1) with 2 runs: RE(0,0) - RE(0,1) + 2 = 2/3 - 1 + 2 = 5/3
    #   (reading end_bases = 1 as given would yield 1 - 1 + 2 = 2)
    g = _game(db, 1)
    h1 = _half(db, g, "away", 1, [
        (0, 0, "1B", 0, 1, 0),
        (0, 1, "HR", 0, 1, 2),
        (0, 0, "SO", 1, 0, 0),
        (1, 0, "GO", 2, 0, 0),
        (2, 0, "FO", 3, 0, 0),
    ])
    _half(db, g, "away", 2, [
        (0, 0, "uBB", 0, 1, 0),
        (0, 1, "GIDP", 2, 0, 0),
        (2, 0, "GO", 3, 0, 0),
    ], start_score=2)
    rv = pa_run_values(db, SEASON)
    assert rv.values[h1[1]] == pytest.approx(5 / 3, abs=TIGHT)


def test_insufficient_data_raises_dedicated_error(db):
    # refresh_stats treats only this error as "no constants for the season".
    _fip_fixture(db)  # pitching only: no PAs for any wOBA event
    with pytest.raises(InsufficientDataError, match="no plate appearances"):
        linear_weights(db, SEASON)
    db.rollback()
    with pytest.raises(InsufficientDataError, match="no innings pitched"):
        fip_constant(db, 2025)
    db.rollback()
    assert issubclass(InsufficientDataError, ValueError)
