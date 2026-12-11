"""Tests for resolving player ids from box score rows."""

from __future__ import annotations

from cpbl_pipeline.model import BatterLine, Event, Game, PA, PitcherLine, TeamSide
from cpbl_pipeline.players import resolve_player_ids


def _batter(pid: str, name: str) -> BatterLine:
    return BatterLine(pid, name, None, *([0] * 18))


def _pitcher(pid: str, name: str) -> PitcherLine:
    return PitcherLine(pid, name, None, *([0] * 11))


def _pa(batter=None, pitcher=None, catcher=None, fielders=None, events=None) -> PA:
    return PA(
        inning=1, pa_round=1, pa_order=1, is_ph=False,
        batter_name=batter, batter_hand=None,
        pitcher_name=pitcher, pitcher_hand=None,
        catcher_name=catcher, fielder_names=fielders or [],
        outs=0, bases=0, balls=0, strikes=0,
        away_score=0, home_score=0,
        end_outs=0, end_bases=0, end_away_score=0, end_home_score=0,
        result="1B", rbi=0, location_code=None, trajectory=None, hardness=None,
        home_we=None, re=None, wpa=None, re24=None,
        events=events or [],
    )


def _side(prefix: str, batters, pitchers, pas=None) -> TeamSide:
    return TeamSide(
        team_id=prefix, team=prefix, line=[],
        batting=[_batter(f"{prefix}-b-{n}", n) if isinstance(n, str) else n for n in batters],
        pitching=[_pitcher(f"{prefix}-p-{n}", n) if isinstance(n, str) else n for n in pitchers],
        pas=pas or [],
    )


def _game(away: TeamSide, home: TeamSide) -> Game:
    return Game(season=2026, kind="regular", seq=1, date=None, stadium="x", away=away, home=home)


def test_resolves_batter_and_pitcher_by_side():
    away = _side("A", ["Ann", "Al"], ["Apt"], pas=[_pa(batter="Ann", pitcher="Hpt", catcher="Hc", fielders=["Hc", "Hpt", None])])
    home = _side("H", ["Hc"], ["Hpt"], pas=[_pa(batter="Hc", pitcher="Apt", catcher="Al")])
    ids, issues = resolve_player_ids(_game(away, home))

    assert ids.batter("away", "Ann") == "A-b-Ann"
    assert ids.batter("home", "Hc") == "H-b-Hc"
    # pitcher lives in the opposite (fielding) side's pitching box
    assert ids.pitcher("away", "Hpt") == "H-p-Hpt"
    assert ids.pitcher("home", "Apt") == "A-p-Apt"
    # fielder: opposite side batting box first, then its pitching box
    assert ids.fielder("away", "Hc") == "H-b-Hc"
    assert ids.fielder("away", "Hpt") == "H-p-Hpt"
    assert ids.fielder("home", "Al") == "A-b-Al"
    assert issues == []


def test_duplicate_name_returns_none_with_issue():
    away = _side("A", ["Ann", "Ann"], ["Apt"], pas=[_pa(batter="Ann", pitcher="Hpt"), _pa(batter="Ann", pitcher="Hpt")])
    home = _side("H", ["Hc"], ["Hpt"])
    ids, issues = resolve_player_ids(_game(away, home))

    assert ids.batter("away", "Ann") is None
    assert len(issues) == 1
    assert issues[0].issue_type == "ambiguous_player_name"
    assert issues[0].severity == "warning"
    assert issues[0].detail["name"] == "Ann"
    assert issues[0].detail["side"] == "away"


def test_unknown_name_returns_none_with_issue_once():
    ghost_event = Event(type="PITCH", pitcher_name="Ghost")
    pas = [_pa(batter="Nobody", pitcher="Hpt", events=[ghost_event]),
           _pa(batter="Nobody", pitcher="Hpt")]
    away = _side("A", ["Ann"], ["Apt"], pas=pas)
    home = _side("H", ["Hc"], ["Hpt"])
    ids, issues = resolve_player_ids(_game(away, home))

    assert ids.batter("away", "Nobody") is None
    assert ids.pitcher("away", "Ghost") is None
    unresolved = [i for i in issues if i.issue_type == "unresolved_player_name"]
    assert sorted(i.detail["name"] for i in unresolved) == ["Ghost", "Nobody"]
    assert all(i.severity == "warning" for i in unresolved)
    assert len(issues) == 2
