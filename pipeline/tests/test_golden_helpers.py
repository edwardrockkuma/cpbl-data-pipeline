"""Fast tests for cpbl_pipeline.golden: the helpers behind the golden-value
script (scripts/fetch_golden.py) and the slow comparison in test_golden.py.
"""

from __future__ import annotations

import pytest

from cpbl_pipeline.golden import (
    PITCHER_COLUMNS,
    Candidate,
    RawRecordRow,
    assemble_record_rows,
    match_players,
    round_half_up,
    to_golden,
)


def test_assemble_record_rows_keys_cells_by_header_with_whitespace_normalized():
    # Text as the browser hands it over: header labels and cells still carry
    # the page's indentation and line breaks.
    headers = ["\n      打擊率\n      ", "（故四）"]
    rows = [
        RawRecordRow(team=" 統一7-ELEVEn獅 ", name="陳傑憲", cells=["0.322", "（4）"]),
        RawRecordRow(team="味全龍", name="\n  林某某 ", cells=["\n      0.300\n  ", "（0）"]),
    ]
    assert assemble_record_rows(headers, rows) == [
        {"team": "統一7-ELEVEn獅", "name": "陳傑憲", "打擊率": "0.322", "（故四）": "（4）"},
        {"team": "味全龍", "name": "林某某", "打擊率": "0.300", "（故四）": "（0）"},
    ]


def test_assemble_record_rows_drops_the_non_active_marker_from_the_name():
    # ▲ marks a non-active player; it is page decoration, not part of the name.
    rows = [RawRecordRow(team="味全龍", name="▲ 某球員", cells=["0.300"])]
    assert assemble_record_rows(["打擊率"], rows) == [
        {"team": "味全龍", "name": "某球員", "打擊率": "0.300"},
    ]


def test_assemble_record_rows_rejects_a_row_whose_cells_do_not_match_the_header():
    # A redesign that adds or drops a column must stop the script, not shift
    # every later value under the wrong label.
    rows = [RawRecordRow(team="味全龍", name="某球員", cells=["0.300"])]
    with pytest.raises(ValueError, match="某球員 has 1 cells, header has 2"):
        assemble_record_rows(["打擊率", "（故四）"], rows)


def test_to_golden_converts_official_cells_and_keeps_displayed_decimals():
    rows = [
        {"team": "味全龍", "name": "蔣銲", "打席": "533", "投球局數": "133.1",
         "四壞": "43", "（故四）": "（0）", "K%": "25.52", "FIP": "2.245",
         "防禦率": "1.49", "ERA+": "218.28"},
        {"team": "統一7-ELEVEn獅", "name": "布雷克", "打席": "579", "投球局數": "150.2",
         "四壞": "16", "（故四）": "（2）", "K%": "16.20", "FIP": "2.389",
         "防禦率": "1.61", "ERA+": "200.98"},
    ]
    records, decimals = to_golden(rows, PITCHER_COLUMNS)
    # Columns we do not compare (ERA+) are dropped; IP 133.1 is 133 1/3
    # innings, i.e. 400 outs; "（2）" is the IBB count.
    assert records[1] == {
        "name": "布雷克", "team": "統一7-ELEVEn獅", "bf": 579, "ip": "150.2",
        "ip_outs": 452, "bb": 16, "ibb": 2, "k_pct": 16.2, "fip": 2.389, "era": 1.61,
    }
    assert records[0]["ip_outs"] == 400 and records[0]["ibb"] == 0
    # Decimals as displayed (16.20 still shows two), used to round ours.
    assert decimals == {"k_pct": 2, "fip": 3, "era": 2}


def test_match_players_by_name_and_team():
    candidates = [
        Candidate("A1", names={"陳傑憲"}, teams={"統一7-ELEVEn獅"}),
        # Traded mid-season: either team matches.
        Candidate("B2", names={"王小明"}, teams={"味全龍", "樂天桃猿"}),
        # Same name on another team: the team tells them apart.
        Candidate("C3", names={"王小明"}, teams={"富邦悍將"}),
        # Renamed: an earlier name also matches.
        Candidate("D4", names={"林新名", "林舊名"}, teams={"中信兄弟"}),
        Candidate("E5", names={"張三"}, teams={"台鋼雄鷹"}),
        Candidate("E6", names={"張三"}, teams={"台鋼雄鷹"}),
    ]
    official = [
        {"name": "陳傑憲", "team": "統一7-ELEVEn獅"},
        {"name": "王小明", "team": "樂天桃猿"},
        {"name": "王小明", "team": "富邦悍將"},
        {"name": "林舊名", "team": "中信兄弟"},
        {"name": "無此人", "team": "味全龍"},
        {"name": "陳傑憲", "team": "味全龍"},       # right name, wrong team
        {"name": "張三", "team": "台鋼雄鷹"},       # two candidates: ambiguous
    ]
    matched, unmatched = match_players(official, candidates)
    assert [(o["name"], o["team"], pid) for o, pid in matched] == [
        ("陳傑憲", "統一7-ELEVEn獅", "A1"),
        ("王小明", "樂天桃猿", "B2"),
        ("王小明", "富邦悍將", "C3"),
        ("林舊名", "中信兄弟", "D4"),
    ]
    assert [(o["name"], reason) for o, reason in unmatched] == [
        ("無此人", "no player with this name and team"),
        ("陳傑憲", "no player with this name and team"),
        ("張三", "2 players with this name and team: E5, E6"),
    ]


def test_match_players_rejects_a_team_name_missing_from_the_mapping():
    # TEAM_NAMES is the one place official team names meet ours; a renamed
    # or new team must fail loudly instead of leaving its players unmatched.
    with pytest.raises(KeyError, match="新球隊"):
        match_players([{"name": "某人", "team": "新球隊"}], [])


def test_round_half_up_rounds_like_the_official_table():
    # Python's round() gives 0.12 for 1/8 (half to even); the official
    # table shows 37/378 = 9.788...% as 9.79 and halves round up.
    assert round_half_up(1 / 8, 2) == 0.13
    assert round_half_up(100 * 37 / 378, 2) == 9.79
    assert round_half_up(2 / 3, 3) == 0.667
    # ERA 9 * 22 / (400 / 3) is exactly 1.485, but the float comes out as
    # 1.4849999999999999; the official table shows 1.49.
    assert round_half_up(9 * 22 / (400 / 3), 2) == 1.49
