import json
from decimal import Decimal
from pathlib import Path

import pytest

from cpbl_pipeline.model import StructuralError
from cpbl_pipeline.parse import parse_game

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "game_small.json"


def _load_small_game() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def test_parse_small_game_counts() -> None:
    game, _issues = parse_game(_load_small_game(), kind="regular")

    assert game.season == 2026
    assert game.kind == "regular"
    assert game.seq == 1
    assert game.away.team == "樂天桃猿"
    assert game.home.team == "中信兄弟"
    assert game.away.line == [1]
    assert game.home.line == [0]

    assert len(game.away.pas) == 3
    assert len(game.home.pas) == 3
    assert len(game.away.pas[1].events) == 2
    assert len(game.away.pas[1].events[1].runners) == 1
    assert game.away.pas[1].events[1].runners[0].runner_name == "陳晨威"
    assert game.away.pas[1].events[1].runners[0].scored is True
    assert len(game.home.pas[2].events) == 3
    assert game.home.pas[2].events[0].type == "SUB"


def test_missing_velocity_is_none() -> None:
    game, _ = parse_game(_load_small_game(), kind="regular")

    first_bunt_pa = game.away.pas[1]
    assert first_bunt_pa.events[0].velocity is None
    assert first_bunt_pa.events[0].coord_x == Decimal("10.0")
    assert first_bunt_pa.events[1].velocity == Decimal("130")


def test_fielder_names_with_null_kept() -> None:
    game, _ = parse_game(_load_small_game(), kind="regular")

    assert game.away.pas[1].fielder_names == ["黃子鵬", None, "許基宏"]


def test_unknown_result_is_warning() -> None:
    game, issues = parse_game(_load_small_game(), kind="regular")

    assert game.away.pas[1].result == "SH_E"
    warnings = [i for i in issues if i.issue_type == "unknown_result_code"]
    assert len(warnings) == 1
    assert warnings[0].severity == "warning"
    assert warnings[0].detail["result"] == "SH_E"


def test_unknown_pitch_type_is_warning() -> None:
    raw = _load_small_game()
    raw["awayPAList"][0]["events"][0]["pitchType"] = "XX"

    game, issues = parse_game(raw, kind="regular")

    assert game.away.pas[0].events[0].pitch_type == "XX"
    assert [i.issue_type for i in issues if i.issue_type == "unknown_pitch_type"] == [
        "unknown_pitch_type"
    ]


def test_bad_pitch_code_raises() -> None:
    raw = _load_small_game()
    raw["homePAList"][1]["events"][0]["pitchCode"] = "Z"

    with pytest.raises(StructuralError, match=r"homePAList\[1\]\.events\[0\]\.pitchCode"):
        parse_game(raw, kind="regular")


def test_bad_event_type_raises() -> None:
    raw = _load_small_game()
    raw["awayPAList"][0]["events"][1]["type"] = "WAT"

    with pytest.raises(StructuralError, match=r"awayPAList\[0\]\.events\[1\]\.type"):
        parse_game(raw, kind="regular")


def test_missing_top_level_field_raises() -> None:
    raw = _load_small_game()
    del raw["homeBatterBox"]

    with pytest.raises(StructuralError, match="homeBatterBox"):
        parse_game(raw, kind="regular")


def test_non_int_seq_raises() -> None:
    raw = _load_small_game()
    raw["seq"] = "1"

    with pytest.raises(StructuralError, match="seq"):
        parse_game(raw, kind="regular")


def test_pa_list_not_array_raises() -> None:
    raw = _load_small_game()
    raw["awayPAList"] = {"oops": 1}

    with pytest.raises(StructuralError, match="awayPAList"):
        parse_game(raw, kind="regular")
