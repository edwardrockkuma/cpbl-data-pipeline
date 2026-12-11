"""Domain dataclasses and exceptions for parsed CPBL games."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any


class StructuralError(Exception):
    """Raised when a game JSON violates required structure, types, or enums."""


@dataclass
class Issue:
    """Data quality issue recorded during parsing or reconciliation."""

    severity: str  # 'error' | 'warning'
    issue_type: str
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class Runner:
    """Runner movement within an event."""

    type: str | None
    runner_name: str | None
    is_out: bool | None
    scored: bool | None
    is_rbi: bool | None
    is_er: bool | None
    er_pitcher_name: str | None


@dataclass
class Event:
    """Single event inside a plate appearance."""

    type: str
    pitch_code: str | None = None
    pitch_type: str | None = None
    velocity: Decimal | None = None
    coord_x: Decimal | None = None
    coord_y: Decimal | None = None
    is_strike: bool | None = None
    is_ball: bool | None = None
    in_play: bool | None = None
    pitcher_name: str | None = None
    runners: list[Runner] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class PA:
    """Plate appearance."""

    inning: int | None
    pa_round: int | None
    pa_order: int | None
    is_ph: bool | None
    batter_name: str | None
    batter_hand: str | None
    pitcher_name: str | None
    pitcher_hand: str | None
    catcher_name: str | None
    fielder_names: list[str | None]
    outs: int | None
    bases: int | None
    balls: int | None
    strikes: int | None
    away_score: int | None
    home_score: int | None
    end_outs: int | None
    end_bases: int | None
    end_away_score: int | None
    end_home_score: int | None
    result: str | None
    rbi: int | None
    location_code: str | None
    trajectory: str | None
    hardness: str | None
    home_we: Decimal | None
    re: Decimal | None
    wpa: Decimal | None
    re24: Decimal | None
    events: list[Event] = field(default_factory=list)


@dataclass
class BatterLine:
    """Batting box score line for a single player."""

    player_id: str
    name: str
    order_no: int | None
    pa: int
    ab: int
    r: int
    h: int
    doubles: int
    triples: int
    hr: int
    rbi: int
    bb: int
    ibb: int
    hbp: int
    so: int
    sh: int
    sf: int
    gidp: int
    sb: int
    cs: int
    e: int


@dataclass
class PitcherLine:
    """Pitching box score line for a single player."""

    player_id: str
    name: str
    order_no: int | None
    ip_outs: int
    np: int
    bf: int
    h: int
    hr: int
    bb: int
    ibb: int
    hb: int
    so: int
    wp: int
    bk: int
    r: int
    er: int


@dataclass
class TeamSide:
    """One side (away or home) of a game."""

    team_id: str
    team: str
    line: list[int]
    batting: list[BatterLine]
    pitching: list[PitcherLine]
    pas: list[PA]


@dataclass
class Game:
    """Parsed CPBL game."""

    season: int
    kind: str
    seq: int
    date: datetime | None
    stadium: str
    away: TeamSide
    home: TeamSide
