"""Tests for the season tables built by refresh_stats.

The league is always Task 10's hand-written fixture (test_run_values:
_weights_fixture for batting and RE, _fip_fixture for the FIP constant), so
the 2026 constants are the fractions worked out there:
    wBB = wHBP = 3848/27855, w1B = 69784/83565, w2B = 3016/3095,
    w3B = 38792/27855, wHR = 10088/5571, lg_woba = 4/9, FIP C = 49/18.
Players under test are added in postseason (challenge) games: those never
feed the league constants (regular season only, D5), so adding them leaves
the fractions above intact, and they check that postseason rows reuse the
season's regular-season constants.
"""

from __future__ import annotations

import pytest

from cpbl_pipeline.stats.refresh import refresh_stats
from test_run_values import (
    SEASON,
    TIGHT,
    _fip_fixture,
    _game,
    _weights_fixture,
)

W_UBB = W_HBP = 3848 / 27855
W_1B = 69784 / 83565
W_2B = 3016 / 3095
W_3B = 38792 / 27855
W_HR = 10088 / 5571
FIP_C = 49 / 18


def _league(conn) -> None:
    _weights_fixture(conn)  # regular seq 1-2, challenge seq 1
    _fip_fixture(conn, first_seq=10)  # regular seq 10, challenge seq 10


def _insert(conn, table: str, **values) -> None:
    cols = ", ".join(values)
    marks = ", ".join(["%s"] * len(values))
    with conn.cursor() as cur:
        cur.execute(
            f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(values.values())
        )
    conn.commit()


def _row(conn, table: str, columns: str, **key) -> dict:
    where = " AND ".join(f"{k} = %s" for k in key)
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT {columns} FROM {table} WHERE {where}", tuple(key.values())
        )
        names = [d.name for d in cur.description]
        rows = cur.fetchall()
    conn.commit()
    assert len(rows) == 1, rows
    return dict(zip(names, rows[0]))


BATTING_RATES = "avg, obp, slg, ops, iso, babip, k_pct, bb_pct, woba"


def test_batting_season_formulas(db):
    _league(db)
    post = _game(db, 20, kind="challenge")
    # PA 30 = AB 25 + BB 3 + HBP 1 + SF 1
    _insert(db, "core.batting_box", game_id=post, side="away", player_id="b1",
            pa=30, ab=25, h=8, doubles=2, triples=1, hr=1, bb=3, ibb=1, hbp=1,
            sf=1, so=6)
    refresh_stats(db)

    b = _row(db, "stats.batting_season", f"pa, ab, h, singles, tb, {BATTING_RATES}",
             season=SEASON, kind="challenge", player_id="b1")
    # 1B = 8 - 2 - 1 - 1 = 4;  TB = 4 + 2*2 + 3*1 + 4*1 = 15
    assert (b["pa"], b["ab"], b["h"], b["singles"], b["tb"]) == (30, 25, 8, 4, 15)
    assert b["avg"] == pytest.approx(8 / 25, abs=TIGHT)          # 0.320
    assert b["obp"] == pytest.approx(12 / 30, abs=TIGHT)         # (8+3+1)/(25+3+1+1)
    assert b["slg"] == pytest.approx(15 / 25, abs=TIGHT)         # 0.600
    assert b["ops"] == pytest.approx(1.0, abs=TIGHT)             # 0.400 + 0.600
    assert b["iso"] == pytest.approx(0.28, abs=TIGHT)            # 0.600 - 0.320
    assert b["babip"] == pytest.approx(7 / 19, abs=TIGHT)        # (8-1)/(25-6-1+1)
    assert b["k_pct"] == pytest.approx(6 / 30, abs=TIGHT)
    # Official CPBL definition: intentional walks are left out of BB%.
    assert b["bb_pct"] == pytest.approx((3 - 1) / 30, abs=TIGHT)
    # wOBA = (wBB*(3-1) + wHBP*1 + w1B*4 + w2B*2 + w3B*1 + wHR*1)
    #        / (25 + 3 - 1 + 1 + 1 = 29)
    # Over the common denominator 83565: wBB 11544, w1B 69784, w2B 81432,
    # w3B 116376, wHR 151320 ->
    #   (2*11544 + 11544 + 4*69784 + 2*81432 + 116376 + 151320) / 83565 / 29
    #   = 744328 / 2423385
    assert b["woba"] == pytest.approx(744328 / 2423385, abs=TIGHT)
    assert b["woba"] == pytest.approx(
        (W_UBB * 2 + W_HBP + W_1B * 4 + W_2B * 2 + W_3B + W_HR) / 29, abs=TIGHT
    )


def test_batting_league_row_equals_league_obp(db):
    # _weights_fixture writes every regular-season batting row under one
    # player id 'team', so that row is the whole league: wOBA is scaled to
    # equal league OBP (4/9), and the box sums are the fixture's totals.
    _league(db)
    refresh_stats(db)
    b = _row(db, "stats.batting_season", f"g, ab, h, tb, {BATTING_RATES}",
             season=SEASON, kind="regular", player_id="team")
    assert (b["g"], b["ab"], b["h"]) == (2, 23, 9)
    # TB = 1B 3 + 2*2 + 3*1 + 4*3 = 22
    assert b["tb"] == 22
    assert b["avg"] == pytest.approx(9 / 23, abs=TIGHT)
    assert b["obp"] == pytest.approx(4 / 9, abs=TIGHT)
    assert b["slg"] == pytest.approx(22 / 23, abs=TIGHT)
    assert b["babip"] == pytest.approx(6 / 21, abs=TIGHT)  # (9-3)/(23-0-3+1)
    assert b["woba"] == pytest.approx(4 / 9, abs=TIGHT)
    # The fixture's box rows leave pa at 0: rates over PA have no denominator.
    assert b["k_pct"] is None and b["bb_pct"] is None


def test_batting_zero_denominators_are_null(db):
    # A pinch runner: in the box, no plate appearance.
    _league(db)
    post = _game(db, 20, kind="challenge")
    _insert(db, "core.batting_box", game_id=post, side="away", player_id="pr")
    refresh_stats(db)
    b = _row(db, "stats.batting_season", f"g, pa, {BATTING_RATES}",
             season=SEASON, kind="challenge", player_id="pr")
    assert (b["g"], b["pa"]) == (1, 0)
    assert all(b[c] is None for c in BATTING_RATES.split(", "))


def _pa(conn, game_id: int, seq: int, result: str, *, pitcher_id: str | None = None,
        batter_id: str | None = None, side: str = "away") -> int:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO core.plate_appearance (game_id, side, seq_in_game,"
            " result, pitcher_id, batter_id) VALUES (%s, %s, %s, %s, %s, %s)"
            " RETURNING id",
            (game_id, side, seq, result, pitcher_id, batter_id),
        )
        pa_id = cur.fetchone()[0]
    conn.commit()
    return pa_id


PITCHING_RATES = "ip, era, whip, k_pct, bb_pct, k_minus_bb_pct, fip, babip"


def test_pitching_season_formulas(db):
    _league(db)
    post = _game(db, 20, kind="challenge")
    _insert(db, "core.pitching_box", game_id=post, side="home", player_id="p9",
            ip_outs=20, bf=30, h=7, hr=2, bb=4, ibb=1, hb=1, so=8, er=5)
    # BABIP comes from the PA log (the box has no SH / SF):
    #   H 3 (1B, 2B, HR), HR 1, AB 6 (1B 2B HR SO SO GO), SO 2, SF 1;
    #   uBB, SH, IGNORE and '' add nothing to these counts.
    #   (3 - 1) / (6 - 2 - 1 + 1) = 2/4
    for i, result in enumerate(
        ["1B", "2B", "HR", "SO", "SO", "GO", "SF", "uBB", "SH", "IGNORE", ""], 1
    ):
        _pa(db, post, i, result, pitcher_id="p9")
    refresh_stats(db)

    p = _row(db, "stats.pitching_season", f"g, ip_outs, bf, {PITCHING_RATES}",
             season=SEASON, kind="challenge", player_id="p9")
    assert (p["g"], p["ip_outs"], p["bf"]) == (1, 20, 30)
    assert p["ip"] == pytest.approx(20 / 3, abs=TIGHT)
    assert p["era"] == pytest.approx(6.75, abs=TIGHT)            # 9*5 / (20/3)
    assert p["whip"] == pytest.approx(1.65, abs=TIGHT)           # (4+7) / (20/3)
    assert p["k_pct"] == pytest.approx(8 / 30, abs=TIGHT)
    assert p["bb_pct"] == pytest.approx(4 / 30, abs=TIGHT)       # BB includes IBB
    assert p["k_minus_bb_pct"] == pytest.approx(4 / 30, abs=TIGHT)
    # (13*2 + 3*(4+1) - 2*8) / (20/3) + 49/18 = 25*3/20 + 49/18
    #   = 135/36 + 98/36 = 233/36  (C from the regular season)
    assert p["fip"] == pytest.approx(233 / 36, abs=TIGHT)
    assert p["babip"] == pytest.approx(0.5, abs=TIGHT)


def test_pitching_league_row_fip_equals_era(db):
    # _fip_fixture's three regular-season pitchers: FIP is built so the league
    # FIP equals league ERA, and p1 alone is checked by hand.
    #   p1: 27 outs (IP 9), ER 5, HR 1, BB 4, HB 0, SO 5
    #   ERA 9*5/9 = 5;  FIP (13 + 12 - 10)/9 + 49/18 = 30/18 + 49/18 = 79/18
    _league(db)
    refresh_stats(db)
    p = _row(db, "stats.pitching_season", f"ip_outs, {PITCHING_RATES}",
             season=SEASON, kind="regular", player_id="p1")
    assert p["ip_outs"] == 27
    assert p["era"] == pytest.approx(5.0, abs=TIGHT)
    assert p["fip"] == pytest.approx(79 / 18, abs=TIGHT)
    # No BF in the fixture box and no PAs pitched by p1: rate denominators are 0.
    assert p["k_pct"] is None and p["babip"] is None


def test_pitching_zero_innings_are_null(db):
    # A reliever who faced batters without recording an out.
    _league(db)
    post = _game(db, 20, kind="challenge")
    _insert(db, "core.pitching_box", game_id=post, side="home", player_id="p0",
            ip_outs=0, bf=3, h=2, bb=1, er=3)
    refresh_stats(db)
    p = _row(db, "stats.pitching_season", PITCHING_RATES,
             season=SEASON, kind="challenge", player_id="p0")
    assert p["ip"] == 0
    assert p["era"] is None and p["whip"] is None and p["fip"] is None
    assert p["bb_pct"] == pytest.approx(1 / 3, abs=TIGHT)


def _pitch(conn, pa_id: int, seq: int, code: str | None, *, pitcher_id="p9",
           pitch_type: str | None = "FF", velocity=None, x=None, y=None) -> None:
    _insert(conn, "core.pitch", pa_id=pa_id, seq_in_pa=seq, pitch_code=code,
            pitch_type=pitch_type, velocity=velocity, coord_x=x, coord_y=y,
            pitcher_id=pitcher_id)


ARSENAL = ("pitches, usage_pct, avg_velo, max_velo, swings, whiffs, whiff_pct")


def test_whiff_counts_try_bunt_as_whiff(db):
    # Swings: SW F FT H FOUL_BUNT TRY_BUNT BUNT; whiffs: SW TRY_BUNT.
    _league(db)
    post = _game(db, 20, kind="challenge")
    pa = _pa(db, post, 1, "SO", pitcher_id="p9")
    for i, code in enumerate(["TRY_BUNT", "FOUL_BUNT", "BUNT", "B", "S"], 1):
        _pitch(db, pa, i, code, pitch_type="SL")
    refresh_stats(db)
    a = _row(db, "stats.pitch_arsenal", ARSENAL, season=SEASON,
             kind="challenge", player_id="p9", pitch_type="SL")
    assert (a["pitches"], a["swings"], a["whiffs"]) == (5, 3, 1)
    assert a["whiff_pct"] == pytest.approx(1 / 3, abs=TIGHT)


def test_pitch_arsenal_usage_velocity_and_whiffs(db):
    _league(db)
    post = _game(db, 20, kind="challenge")
    pa = _pa(db, post, 1, "1B", pitcher_id="p9")
    # FF x4: SW 150, F 148, H (no velocity), B 146
    _pitch(db, pa, 1, "SW", velocity=150)
    _pitch(db, pa, 2, "F", velocity=148)
    _pitch(db, pa, 3, "H")
    _pitch(db, pa, 4, "B", velocity=146)
    # SL x2, never swung at; one untyped pitch counts toward no row and no
    # usage denominator; upstream's code SW as a pitch type is kept as is.
    _pitch(db, pa, 5, "B", pitch_type="SL", velocity=130)
    _pitch(db, pa, 6, "S", pitch_type="SL", velocity=131)
    _pitch(db, pa, 7, "S", pitch_type=None, velocity=140)
    _pitch(db, pa, 8, "S", pitch_type="SW", velocity=120)
    refresh_stats(db)

    ff = _row(db, "stats.pitch_arsenal", ARSENAL, season=SEASON,
              kind="challenge", player_id="p9", pitch_type="FF")
    assert ff["pitches"] == 4
    assert ff["usage_pct"] == pytest.approx(4 / 7, abs=TIGHT)    # 7 typed pitches
    assert ff["avg_velo"] == pytest.approx(148, abs=TIGHT)      # (150+148+146)/3
    assert ff["max_velo"] == pytest.approx(150, abs=TIGHT)
    assert (ff["swings"], ff["whiffs"]) == (3, 1)               # SW F H; SW
    assert ff["whiff_pct"] == pytest.approx(1 / 3, abs=TIGHT)

    sl = _row(db, "stats.pitch_arsenal", ARSENAL, season=SEASON,
              kind="challenge", player_id="p9", pitch_type="SL")
    assert sl["usage_pct"] == pytest.approx(2 / 7, abs=TIGHT)
    assert sl["avg_velo"] == pytest.approx(130.5, abs=TIGHT)
    assert (sl["swings"], sl["whiffs"], sl["whiff_pct"]) == (0, 0, None)

    sw = _row(db, "stats.pitch_arsenal", "pitches, usage_pct", season=SEASON,
              kind="challenge", player_id="p9", pitch_type="SW")
    assert sw["usage_pct"] == pytest.approx(1 / 7, abs=TIGHT)
    with db.cursor() as cur:
        cur.execute("SELECT count(*), sum(usage_pct) FROM stats.pitch_arsenal")
        count, total = cur.fetchone()
    db.commit()
    assert count == 3
    assert total == pytest.approx(1.0, abs=TIGHT)


def _zone_rows(conn) -> dict[tuple, tuple]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT season, kind, player_id, role, zone, pitches, swings, whiffs"
            " FROM stats.zone_split"
        )
        rows = cur.fetchall()
    conn.commit()
    return {r[:5]: r[5:] for r in rows}


def test_zone_split_by_pitcher_and_batter(db):
    _league(db)
    post = _game(db, 20, kind="challenge")
    pa1 = _pa(db, post, 1, "SO", pitcher_id="p9", batter_id="b1")
    pa2 = _pa(db, post, 2, "GO", pitcher_id="p9", batter_id=None)
    _pitch(db, pa1, 1, "SW", x=0, y=0)        # zone 5, swing + whiff
    _pitch(db, pa1, 2, "F", x=10, y=-5)       # zone 5, swing
    _pitch(db, pa1, 3, "B", x=-60, y=10)      # zone 11
    _pitch(db, pa1, 4, "S", x=None, y=None)   # no location: excluded
    _pitch(db, pa2, 1, "H", x=50, y=60)       # zone 3; PA has no batter id
    _pitch(db, pa2, 2, "B", x=5, y=5, pitcher_id=None)  # no pitcher id
    refresh_stats(db)

    k = (SEASON, "challenge")
    assert _zone_rows(db) == {
        (*k, "p9", "pitcher", 5): (2, 2, 1),
        (*k, "p9", "pitcher", 11): (1, 0, 0),
        (*k, "p9", "pitcher", 3): (1, 1, 0),
        (*k, "b1", "batter", 5): (2, 2, 1),
        (*k, "b1", "batter", 11): (1, 0, 0),
    }


def test_qualified_uses_most_games_by_any_team(db):
    # Challenge games A-B, B-A, A-C: A played 3, B 2, C 1 -> team_games 3.
    # Thresholds: PA 3 * 3.1 = 9.3, IP 3 * 1 = 3. The fixture's games have
    # no team ids, so the regular season has no row.
    from test_run_values import PUBLISHED

    _league(db)
    for seq, away, home in [(31, "A", "B"), (32, "B", "A"), (33, "A", "C")]:
        _insert(db, "core.game", season=SEASON, kind="challenge", seq=seq,
                away_team_id=away, home_team_id=home,
                source_published_at=PUBLISHED)
    refresh_stats(db)
    with db.cursor() as cur:
        cur.execute(
            "SELECT season, kind, team_games, min_pa, min_ip FROM stats.qualified"
        )
        rows = cur.fetchall()
    db.commit()
    assert len(rows) == 1
    season, kind, team_games, min_pa, min_ip = rows[0]
    assert (season, kind, team_games) == (SEASON, "challenge", 3)
    assert min_pa == pytest.approx(9.3, abs=TIGHT)
    assert min_ip == 3


STATS_TABLES = ("batting_season", "pitching_season", "pitch_arsenal",
                "zone_split", "qualified")


def _snapshot(conn) -> dict[str, list[tuple]]:
    out = {}
    with conn.cursor() as cur:
        for table in STATS_TABLES:
            cur.execute(f"SELECT * FROM stats.{table} ORDER BY 1, 2, 3, 4")
            out[table] = cur.fetchall()
    conn.commit()
    return out


def _rich_league(conn) -> None:
    """_league plus a postseason game with a row in every stats table."""
    from test_run_values import PUBLISHED

    _league(conn)
    post = _game(conn, 20, kind="challenge")
    _insert(conn, "core.batting_box", game_id=post, side="away", player_id="b1",
            pa=4, ab=4, h=1)
    _insert(conn, "core.pitching_box", game_id=post, side="home",
            player_id="p9", ip_outs=3, bf=4, h=1, so=1)
    pa = _pa(conn, post, 1, "SO", pitcher_id="p9", batter_id="b1")
    _pitch(conn, pa, 1, "SW", velocity=150, x=0, y=0)
    _insert(conn, "core.game", season=SEASON, kind="challenge", seq=21,
            away_team_id="A", home_team_id="B", source_published_at=PUBLISHED)


def test_refresh_is_idempotent(db):
    _rich_league(db)
    refresh_stats(db)
    first = _snapshot(db)
    assert all(first[t] for t in STATS_TABLES), first
    refresh_stats(db)
    assert _snapshot(db) == first


def test_refresh_rebuilds_only_the_given_seasons(db):
    _rich_league(db)
    refresh_stats(db)
    before = _snapshot(db)
    # A 2025 postseason game appears; refreshing 2025 only must not touch 2026.
    old = _game(db, 1, kind="challenge", season=2025)
    _insert(db, "core.batting_box", game_id=old, side="away", player_id="b1",
            pa=3, ab=3, h=3)
    # And 2026 changes without a refresh of 2026: its rows stay as they were.
    with db.cursor() as cur:
        cur.execute("SELECT id FROM core.game WHERE season = %s AND kind ="
                    " 'challenge' AND seq = 20", (SEASON,))
        game_2026 = cur.fetchone()[0]
    db.commit()
    _insert(db, "core.batting_box", game_id=game_2026, side="home",
            player_id="late", pa=1, ab=1)
    refresh_stats(db, seasons=[2025])
    after = _snapshot(db)
    new_rows = [r for r in after["batting_season"] if r[0] == 2025]
    assert [(r[0], r[1], r[2]) for r in new_rows] == [(2025, "challenge", "b1")]
    assert [r for r in after["batting_season"] if r[0] == SEASON] \
        == before["batting_season"]


def test_season_without_league_constants_gets_null_woba_and_fip(db):
    # 2025 has only a postseason game: no regular season to derive weights
    # from, so wOBA and FIP are NULL rather than borrowed or made up, while
    # the plain rates are still computed.
    old = _game(db, 1, kind="challenge", season=2025)
    _insert(db, "core.batting_box", game_id=old, side="away", player_id="b1",
            pa=4, ab=4, h=2)
    _insert(db, "core.pitching_box", game_id=old, side="home", player_id="p9",
            ip_outs=3, bf=4, er=1)
    refresh_stats(db)
    b = _row(db, "stats.batting_season", "avg, woba", season=2025,
             kind="challenge", player_id="b1")
    assert b["avg"] == pytest.approx(0.5, abs=TIGHT)
    assert b["woba"] is None
    p = _row(db, "stats.pitching_season", "era, fip", season=2025,
             kind="challenge", player_id="p9")
    assert p["era"] == pytest.approx(9.0, abs=TIGHT)  # 9 * 1 / (3/3)
    assert p["fip"] is None


def test_refresh_requires_idle_connection(db):
    with db.cursor() as cur:
        cur.execute("SELECT 1")  # opens a transaction
    with pytest.raises(RuntimeError, match="idle"):
        refresh_stats(db)
    db.rollback()


def test_stale_league_constants_are_dropped(db):
    # The regular season's games disappear after a refresh (e.g. reloaded
    # under another kind): the old constants must not keep feeding wOBA.
    _rich_league(db)
    refresh_stats(db)
    with db.cursor() as cur:
        cur.execute("DELETE FROM core.game WHERE kind = 'regular'")
    db.commit()
    refresh_stats(db)
    b = _row(db, "stats.batting_season", "woba", season=SEASON,
             kind="challenge", player_id="b1")
    assert b["woba"] is None
    with db.cursor() as cur:
        cur.execute("SELECT count(*) FROM stats.league_constants")
        assert cur.fetchone()[0] == 0
    db.commit()


def test_unexpected_error_in_league_constants_propagates(db, monkeypatch):
    # Only "not enough data" (InsufficientDataError) means "no constants for
    # this season". Any other error is a bug: refresh must fail loudly instead
    # of quietly writing NULL wOBA / FIP, and the existing stats stay as is.
    import cpbl_pipeline.stats.refresh as refresh_module

    _rich_league(db)
    refresh_stats(db)
    before = _snapshot(db)

    def broken(conn, season):
        raise ValueError("a bug, not missing data")

    monkeypatch.setattr(refresh_module, "compute_league_constants", broken)
    with pytest.raises(ValueError, match="a bug"):
        refresh_stats(db)
    assert _snapshot(db) == before
    with db.cursor() as cur:
        cur.execute("SELECT count(*) FROM stats.league_constants")
        assert cur.fetchone()[0] == 1
    db.commit()
