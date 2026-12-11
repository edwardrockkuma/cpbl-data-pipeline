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
    assert game.away.pas[1].events[1].runners[0].type == "PA"
    assert game.away.pas[1].events[1].runners[0].runner_name == "林立"
    assert game.away.pas[1].events[1].runners[0].scored is False
    hr_runner = game.away.pas[0].events[-1].runners[0]
    assert hr_runner.runner_name == "陳晨威"
    assert hr_runner.scored is True
    assert hr_runner.is_rbi is True
    assert hr_runner.is_er is True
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


@pytest.mark.parametrize("blank", ["", " ", "  \t"])
def test_blank_pitch_type_is_none_without_warning(blank: str) -> None:
    # Real data has 256 pitches with pitchType ''. Like an empty velocity, it
    # means "not recorded": stored as NULL, no issue.
    raw = _load_small_game()
    raw["awayPAList"][0]["events"][0]["pitchType"] = blank

    game, issues = parse_game(raw, kind="regular")

    assert game.away.pas[0].events[0].pitch_type is None
    assert not [i for i in issues if i.issue_type == "unknown_pitch_type"]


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


@pytest.mark.parametrize(
    ("mutate", "path"),
    [
        (lambda r: r["awayBatterBox"].__setitem__(2, None), r"awayBatterBox\[2\]"),
        (lambda r: r["homePitcherBox"].__setitem__(0, "x"), r"homePitcherBox\[0\]"),
        (
            lambda r: r["homePAList"][0]["events"][1]["runners"].append(None),
            r"homePAList\[0\]\.events\[1\]\.runners\[0\]",
        ),
    ],
)
def test_non_object_rows_raise_structural_error(mutate, path) -> None:
    raw = _load_small_game()
    mutate(raw)

    with pytest.raises(StructuralError, match=path):
        parse_game(raw, kind="regular")


@pytest.mark.parametrize("bad", ["missing", ""])
def test_box_row_without_player_id_raises(bad) -> None:
    raw = _load_small_game()
    if bad == "missing":
        del raw["homePitcherBox"][0]["playerId"]
    else:
        raw["homePitcherBox"][0]["playerId"] = ""

    with pytest.raises(StructuralError, match=r"homePitcherBox\[0\]\.playerId"):
        parse_game(raw, kind="regular")


def test_missing_box_field_defaults_zero_with_warning() -> None:
    raw = _load_small_game()
    del raw["awayBatterBox"][1]["SB"]
    raw["homePitcherBox"][0]["ER"] = ""

    game, issues = parse_game(raw, kind="regular")

    assert game.away.batting[1].sb == 0
    assert game.home.pitching[0].er == 0
    found = sorted(
        (i.detail["path"], i.detail["field"]) for i in issues if i.issue_type == "missing_box_field"
    )
    assert found == [("awayBatterBox[1]", "SB"), ("homePitcherBox[0]", "ER")]
    assert all(i.severity == "warning" for i in issues if i.issue_type == "missing_box_field")


def test_complete_box_rows_produce_no_missing_field_issue() -> None:
    _game, issues = parse_game(_load_small_game(), kind="regular")

    assert [i for i in issues if i.issue_type == "missing_box_field"] == []


def test_pitcher_line_has_no_wp_bk() -> None:
    game, _ = parse_game(_load_small_game(), kind="regular")

    assert not hasattr(game.home.pitching[0], "wp")
    assert not hasattr(game.home.pitching[0], "bk")


def test_non_numeric_box_value_error_names_path() -> None:
    raw = _load_small_game()
    raw["awayBatterBox"][0]["HR"] = "abc"

    with pytest.raises(StructuralError, match=r"awayBatterBox\[0\]\.HR"):
        parse_game(raw, kind="regular")


def test_duplicate_pitcher_row_is_dropped_with_warning() -> None:
    # Seen in real data (2024 G273): the same pitcher listed twice, identical stats.
    raw = _load_small_game()
    dup = dict(raw["homePitcherBox"][0], order=99)
    raw["homePitcherBox"].append(dup)
    before = len(raw["homePitcherBox"]) - 1

    game, issues = parse_game(raw, kind="regular")

    assert len(game.home.pitching) == before
    (issue,) = [i for i in issues if i.issue_type == "duplicate_box_row"]
    assert issue.severity == "warning"
    assert issue.detail["path"] == f"homePitcherBox[{before}]"
    assert issue.detail["player_id"] == dup["playerId"]
    assert issue.detail["identical"] is True


@pytest.mark.parametrize("bad", [" ", "137a", "12+"])
def test_garbled_velocity_is_null_with_warning(bad: str) -> None:
    # Seen in real data (e.g. ' ', '137a', '12+'): velocity is optional, so a typo
    # in it must not reject the whole game (D4: only structural errors reject).
    raw = _load_small_game()
    raw["awayPAList"][1]["events"][1]["velocity"] = bad

    game, issues = parse_game(raw, kind="regular")

    assert game.away.pas[1].events[1].velocity is None
    (issue,) = [i for i in issues if i.issue_type == "invalid_velocity"]
    assert issue.severity == "warning"
    assert issue.detail == {"path": "awayPAList[1].events[1].velocity", "value": bad}


@pytest.mark.parametrize("bad", ["1441", "451", "171", "49.9", "0", "-140", "NaN", "Infinity"])
def test_out_of_range_velocity_is_null_with_warning(bad: str) -> None:
    # Real data has values like 1441 and 451 km/h (dropped decimal point or
    # typo). The fastest pitch ever is about 169 km/h, so anything outside
    # [50, 170] is treated like a garbled value: dropped, game kept (D4).
    raw = _load_small_game()
    raw["awayPAList"][1]["events"][1]["velocity"] = bad

    game, issues = parse_game(raw, kind="regular")

    assert game.away.pas[1].events[1].velocity is None
    (issue,) = [i for i in issues if i.issue_type == "invalid_velocity"]
    assert issue.severity == "warning"
    assert issue.detail == {
        "path": "awayPAList[1].events[1].velocity",
        "value": bad,
        "reason": "out_of_range",
    }


@pytest.mark.parametrize("ok", ["50", "170", "169.9", "92.5"])
def test_velocity_range_bounds_are_inclusive(ok: str) -> None:
    raw = _load_small_game()
    raw["awayPAList"][1]["events"][1]["velocity"] = ok

    game, issues = parse_game(raw, kind="regular")

    assert game.away.pas[1].events[1].velocity == Decimal(ok)
    assert not [i for i in issues if i.issue_type == "invalid_velocity"]


def test_non_identical_duplicate_pitcher_rows_are_summed() -> None:
    raw = _load_small_game()
    first = raw["homePitcherBox"][0]
    second = dict(first, order=99, IPOuts=2, NP=7, BF=3, SO=1)
    raw["homePitcherBox"].append(second)
    n = len(raw["homePitcherBox"])

    game, issues = parse_game(raw, kind="regular")

    assert len(game.home.pitching) == n - 1
    line = game.home.pitching[0]
    assert line.order_no == first["order"]
    assert line.ip_outs == first["IPOuts"] + 2
    assert line.np == first["NP"] + 7
    assert line.bf == first["BF"] + 3
    assert line.so == first["SO"] + 1
    (issue,) = [i for i in issues if i.issue_type == "duplicate_box_row"]
    assert issue.detail["identical"] is False


def test_non_identical_duplicate_batter_rows_are_summed() -> None:
    raw = _load_small_game()
    first = raw["awayBatterBox"][0]
    raw["awayBatterBox"].append(dict(first, order=99, PA=1, AB=1, H=1, HR=1, RBI=2))
    n = len(raw["awayBatterBox"])

    game, issues = parse_game(raw, kind="regular")

    assert len(game.away.batting) == n - 1
    line = game.away.batting[0]
    assert line.order_no == first["order"]
    assert (line.pa, line.ab, line.h, line.hr) == (
        first["PA"] + 1, first["AB"] + 1, first["H"] + 1, first["HR"] + 1,
    )
    assert line.rbi == first["RBI"] + 2
    (issue,) = [i for i in issues if i.issue_type == "duplicate_box_row"]
    assert issue.detail["identical"] is False
