"""Tests for reconciling plate appearances against box scores."""

from __future__ import annotations

import json
from pathlib import Path

from cpbl_pipeline.parse import parse_game
from cpbl_pipeline.players import resolve_player_ids
from cpbl_pipeline.reconcile import reconcile

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "game_small.json"


def _run(mutate=None):
    raw = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    if mutate:
        mutate(raw)
    game, _ = parse_game(raw, kind="regular")
    ids, _ = resolve_player_ids(game)
    return reconcile(game, ids)


def test_consistent_game_has_no_issues():
    assert _run() == []


def test_batter_hr_mismatch_reported():
    def mutate(raw):
        raw["awayBatterBox"][0]["HR"] = 2

    issues = _run(mutate)
    hr = [i for i in issues if i.issue_type == "batter_box_mismatch"]
    assert len(hr) == 1
    assert hr[0].severity == "warning"
    assert hr[0].detail["field"] == "HR"
    assert hr[0].detail["player_id"] == "B_A1"
    assert hr[0].detail["from_pa"] == 1
    assert hr[0].detail["from_box"] == 2


def test_pitcher_np_counts_pitch_events_only():
    # 陳韻文's PA has a SUB event plus 2 PITCH events; box NP is 2.
    assert _run() == []

    def mutate(raw):
        raw["awayPitcherBox"][1]["NP"] = 3  # what you'd get by counting the SUB

    issues = _run(mutate)
    assert len(issues) == 1
    assert issues[0].issue_type == "pitcher_box_mismatch"
    assert issues[0].detail["field"] == "NP"
    assert issues[0].detail["player_id"] == "P_A2"
    assert issues[0].detail["from_pa"] == 2
    assert issues[0].detail["from_box"] == 3


def test_score_mismatch_reported():
    def mutate(raw):
        raw["homeScores"] = ["2"]

    issues = _run(mutate)
    assert len(issues) == 1
    assert issues[0].issue_type == "score_mismatch"
    assert issues[0].detail == {"side": "home", "from_pa": 0, "from_line": 2}


def test_box_row_with_no_pas_is_compared():
    def mutate(raw):
        extra = dict(raw["awayBatterBox"][0], playerId="B_A9", playerName="路人", PA=1, AB=1, H=0, HR=0)
        raw["awayBatterBox"].append(extra)

    issues = _run(mutate)
    fields = {i.detail["field"] for i in issues if i.detail["player_id"] == "B_A9"}
    assert fields == {"PA", "AB"}


def test_result_codes_that_end_no_pa_count_nowhere():
    # Real data: '' marks a PA record that never finished (e.g. a runner made the
    # 3rd out), and IGNORE is likewise not a plate appearance. Neither adds to the
    # batter's PA/AB nor the pitcher's BF.
    for code in ("", "IGNORE"):
        def mutate(raw, code=code):
            extra = json.loads(json.dumps(raw["awayPAList"][0]))
            extra["result"] = code
            extra["events"] = []
            raw["awayPAList"].append(extra)

        assert _run(mutate) == [], code


def test_sacrifice_bunt_with_fielders_choice_is_not_an_at_bat():
    from cpbl_pipeline.constants import counting_fields

    assert counting_fields("SH_FC") == frozenset({"PA", "SH"})
