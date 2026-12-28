"""Our 2026 regular-season stats against the official CPBL figures (D6).

Slow tests: they need the dev database (DATABASE_URL, default database
`cpbl`) loaded with the whole 2026 season, and are skipped by the default
run (pyproject addopts `-m 'not slow'`). Run them with
    uv run pytest -m slow tests/test_golden.py -v
The module first rebuilds the 2026 stats.* rows with the current code
(refresh_stats), so the comparison always reflects this checkout.

The official numbers are not in the repo, because they belong to the CPBL
site. `make golden` writes them to tests/golden/cpbl_2026_regular.json (git
ignored); without that file this module is skipped. scripts/fetch_golden.py
reads them from https://www.cpbl.com.tw/stats/recordall: the
qualified batters and pitchers of the official default list. Players are
matched by name + team (official ids differ from Rebas ids); unmatched
players are listed and fail the test rather than being dropped.

Compared: AVG, OBP, SLG, K%, BB%, BABIP for batters; ERA, WHIP, K%, BB%,
BABIP for pitchers, equal after rounding ours (halves up) to the decimals the
official table shows; FIP within 0.010. There is no wOBA test: the official
site publishes no raw wOBA (the advanced-stats site only shows percentile
ranks), so our wOBA has no official value to compare with.

A difference is explained, never fitted: weights and the FIP constant are
derived from the league (D5) and are not tuned to match (D6). Differences
traced to the data rather than the formulas are listed in KNOWN_DIFFERENCES
with the evidence; they are printed but do not fail the test, and an entry
that stops differing fails it, so the list cannot go stale.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from statistics import mean

import psycopg
import pytest

from cpbl_pipeline.db import connect
from cpbl_pipeline.golden import Candidate, match_players, round_half_up
from cpbl_pipeline.stats.refresh import refresh_stats

pytestmark = pytest.mark.slow

DEFAULT_DATABASE_URL = "postgresql://cpbl:cpbl@localhost:5434/cpbl"
GOLDEN_PATH = Path(__file__).parent / "golden" / "cpbl_2026_regular.json"
# Read at import time, so a missing file has to skip the module here: the slow
# marker only deselects tests after collection.
if not GOLDEN_PATH.exists():
    pytest.skip(
        "official CPBL figures are not in the repo; run `make golden` first",
        allow_module_level=True,
    )
GOLDEN = json.loads(GOLDEN_PATH.read_text("utf-8"))
SEASON, KIND = GOLDEN["season"], GOLDEN["kind"]
PERCENT_KEYS = {"k_pct", "bb_pct"}   # official shows these in percent
FIP_TOLERANCE = 0.010

# (group, official name, metric) -> why ours differs. Every entry was checked
# against raw.data_quality_issue: none of these players' games has a box
# mismatch, so Rebas's box and PA log agree with each other and the
# difference is between Rebas's record and the official one.
KNOWN_DIFFERENCES: dict[tuple[str, str, str], str] = {
    **{
        ("batters", "江坤宇", metric): "Rebas box H 96, official H 97 (PA, AB, BB, SO, SF equal)"
        for metric in ("avg", "obp", "slg", "babip")
    },
    ("pitchers", "艾速特", "era"): "Rebas box ER 40, official ER 39 (IP equal)",
    ("pitchers", "鋼龍", "whip"): "Rebas box H 127, official H 128 (IP, BB equal)",
    ("pitchers", "鋼龍", "babip"): "Rebas H 127, official H 128",
    # Pitcher BABIP's denominator (AB - SO - HR + SF) comes from the PA log;
    # the official table does not show pitcher AB / SF, so which PA is
    # classified differently cannot be pinned down. H, HR, SO, BB, BF are
    # equal; the official value implies a denominator 1-2 smaller.
    ("pitchers", "鈴木駿輔", "babip"): "denominator 343 ours, 342 implied by official",
    ("pitchers", "曾家輝", "babip"): "denominator 359 ours, 358 implied by official",
    ("pitchers", "獅帝芬", "babip"): "denominator 388 ours, 386 implied by official",
}


@pytest.fixture(scope="module")
def dev():
    conn = connect(os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL))
    try:
        refresh_stats(conn, [SEASON])
        yield conn
    finally:
        conn.close()


def _candidates(conn: psycopg.Connection, box_table: str) -> list[Candidate]:
    """Every player with a `box_table` row in the season: all their names
    (current and earlier) and every team they played for."""
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT b.player_id,
                   array_agg(DISTINCT CASE b.side WHEN 'away' THEN g.away_team
                                                  ELSE g.home_team END),
                   (SELECT array_agg(DISTINCT n) FROM (
                        SELECT name AS n FROM core.player WHERE player_id = b.player_id
                        UNION SELECT name FROM core.player_name WHERE player_id = b.player_id
                    ) names)
            FROM {box_table} b
            JOIN core.game g ON g.id = b.game_id
            WHERE g.season = %s AND g.kind = %s
            GROUP BY b.player_id
            """,
            (SEASON, KIND),
        )
        return [
            Candidate(pid, names=set(names or ()), teams=set(teams) - {None})
            for pid, teams, names in cur.fetchall()
        ]


def _ours(conn: psycopg.Connection, table: str, keys: list[str]) -> dict[str, dict]:
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT player_id, {', '.join(keys)} FROM {table}"
            " WHERE season = %s AND kind = %s",
            (SEASON, KIND),
        )
        return {row[0]: dict(zip(keys, row[1:])) for row in cur.fetchall()}


def _compare(conn, group: str, box_table: str, stats_table: str) -> None:
    official = GOLDEN[group]
    decimals: dict[str, int] = GOLDEN["decimals"][group]
    matched, unmatched = match_players(official, _candidates(conn, box_table))
    ours = _ours(conn, stats_table, sorted(decimals))

    failures: list[str] = []
    known: list[str] = []
    still_known = {k for k in KNOWN_DIFFERENCES if k[0] == group}
    summary: list[str] = [
        f"{group}: {len(official)} official, {len(matched)} matched, {len(unmatched)} unmatched"
    ]
    for record, reason in unmatched:
        failures.append(f"unmatched {record['name']} ({record['team']}): {reason}")

    for key, places in decimals.items():
        scale = 100 if key in PERCENT_KEYS else 1
        diffs: list[float] = []
        bad = 0
        for record, player_id in matched:
            value = ours[player_id][key]
            if value is None:
                failures.append(f"{key} {record['name']}: ours is NULL")
                bad += 1
                continue
            value *= scale
            diffs.append(value - record[key])
            if key == "fip":
                ok = abs(value - record[key]) <= FIP_TOLERANCE
            else:
                ok = round_half_up(value, places) == record[key]
            if not ok:
                bad += 1
                line = (f"{key} {record['name']} ({record['team']}):"
                        f" official {record[key]}, ours {value:.{places + 2}f}")
                reason = KNOWN_DIFFERENCES.get((group, record["name"], key))
                if reason:
                    still_known.discard((group, record["name"], key))
                    known.append(f"{line} [known: {reason}]")
                else:
                    failures.append(line)
        summary.append(
            f"  {key}: {len(matched) - bad}/{len(matched)} pass,"
            f" mean signed diff (ours - official) {mean(diffs) if diffs else 0:+.4f}"
        )
    summary.append(f"  known data differences: {len(known)}")
    failures += [f"known difference no longer differs: {k}" for k in sorted(still_known)]
    print("\n".join(summary + known))
    assert not failures, "\n".join(summary + failures)


def test_golden_batting(dev):
    _compare(dev, "batters", "core.batting_box", "stats.batting_season")


def test_golden_pitching(dev):
    _compare(dev, "pitchers", "core.pitching_box", "stats.pitching_season")
