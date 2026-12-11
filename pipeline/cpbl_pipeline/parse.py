"""Parse and validate Rebas Open Data single-game JSON."""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from cpbl_pipeline.constants import EVENT_TYPES, PITCH_CODES, PITCH_TYPES, RESULT_CODES
from cpbl_pipeline.model import (
    BatterLine,
    Event,
    Game,
    Issue,
    PA,
    PitcherLine,
    Runner,
    StructuralError,
    TeamSide,
)

_SEASON_RE = re.compile(r"^CPBL-(\d{4})")


def _require(raw: Any, key: str, path: str) -> Any:
    """Return raw[key] or raise StructuralError naming the field path."""
    if not isinstance(raw, dict):
        raise StructuralError(f"Expected object at {path}")
    if key not in raw or raw[key] is None:
        raise StructuralError(f"Missing required field {path}.{key}" if path else f"Missing required field {key}")
    return raw[key]


def _require_list(raw: dict[str, Any], key: str, path: str = "") -> list[Any]:
    value = _require(raw, key, path)
    if not isinstance(value, list):
        raise StructuralError(f"Expected array at {path + '.' if path else ''}{key}")
    return value


def _to_decimal(value: Any, path: str) -> Decimal | None:
    """Convert numeric or string value to Decimal; empty/None becomes None."""
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation as exc:
        raise StructuralError(f"Invalid decimal at {path}: {value!r}") from exc


def _to_int(value: Any, default: int = 0) -> int:
    if value is None or value == "":
        return default
    return int(value)


def _to_opt_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    return int(value)


def _parse_date(value: Any, path: str) -> datetime | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise StructuralError(f"Expected string date at {path}")
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise StructuralError(f"Invalid ISO date at {path}: {value!r}") from exc


def _parse_batter(raw: dict[str, Any]) -> BatterLine:
    return BatterLine(
        player_id=str(raw.get("playerId", "")),
        name=str(raw.get("playerName", "")),
        order_no=_to_opt_int(raw.get("order")),
        pa=_to_int(raw.get("PA")),
        ab=_to_int(raw.get("AB")),
        r=_to_int(raw.get("R")),
        h=_to_int(raw.get("H")),
        doubles=_to_int(raw.get("2B")),
        triples=_to_int(raw.get("3B")),
        hr=_to_int(raw.get("HR")),
        rbi=_to_int(raw.get("RBI")),
        bb=_to_int(raw.get("BB")),
        ibb=_to_int(raw.get("IBB")),
        hbp=_to_int(raw.get("HBP")),
        so=_to_int(raw.get("SO")),
        sh=_to_int(raw.get("SH")),
        sf=_to_int(raw.get("SF")),
        gidp=_to_int(raw.get("GIDP")),
        sb=_to_int(raw.get("SB")),
        cs=_to_int(raw.get("CS")),
        e=_to_int(raw.get("E")),
    )


def _parse_pitcher(raw: dict[str, Any]) -> PitcherLine:
    return PitcherLine(
        player_id=str(raw.get("playerId", "")),
        name=str(raw.get("playerName", "")),
        order_no=_to_opt_int(raw.get("order")),
        ip_outs=_to_int(raw.get("IPOuts")),
        np=_to_int(raw.get("NP")),
        bf=_to_int(raw.get("BF")),
        h=_to_int(raw.get("H")),
        hr=_to_int(raw.get("HR")),
        bb=_to_int(raw.get("BB")),
        ibb=_to_int(raw.get("IBB")),
        hb=_to_int(raw.get("HB")),
        so=_to_int(raw.get("SO")),
        wp=_to_int(raw.get("WP")),
        bk=_to_int(raw.get("BK")),
        r=_to_int(raw.get("R")),
        er=_to_int(raw.get("ER")),
    )


def _parse_runner(raw: dict[str, Any]) -> Runner:
    return Runner(
        type=raw.get("type"),
        runner_name=raw.get("runnerName"),
        is_out=raw.get("isOut"),
        scored=raw.get("scored"),
        is_rbi=raw.get("isRBI"),
        is_er=raw.get("isER"),
        er_pitcher_name=raw.get("ERPitcherName"),
    )


def _parse_event(raw: Any, path: str, issues: list[Issue]) -> Event:
    ev_type = _require(raw, "type", path)
    if ev_type not in EVENT_TYPES:
        raise StructuralError(f"Invalid event type at {path}.type: {ev_type!r}")

    pitch_code = raw.get("pitchCode")
    if ev_type == "PITCH" and pitch_code not in PITCH_CODES:
        raise StructuralError(f"Invalid pitchCode at {path}.pitchCode: {pitch_code!r}")

    pitch_type = raw.get("pitchType")
    if pitch_type is not None and pitch_type != "" and pitch_type not in PITCH_TYPES:
        issues.append(
            Issue("warning", "unknown_pitch_type", {"path": f"{path}.pitchType", "pitch_type": pitch_type})
        )

    runners_raw = raw.get("runners") or []
    if not isinstance(runners_raw, list):
        raise StructuralError(f"Expected array at {path}.runners")
    return Event(
        type=ev_type,
        pitch_code=pitch_code,
        pitch_type=pitch_type,
        velocity=_to_decimal(raw.get("velocity"), f"{path}.velocity"),
        coord_x=_to_decimal(raw.get("coordX"), f"{path}.coordX"),
        coord_y=_to_decimal(raw.get("coordY"), f"{path}.coordY"),
        is_strike=raw.get("isStrike"),
        is_ball=raw.get("isBall"),
        in_play=raw.get("inPlay"),
        pitcher_name=raw.get("pitcherName"),
        runners=[_parse_runner(r) for r in runners_raw],
        detail={k: v for k, v in raw.items() if k != "runners"},
    )


def _parse_pa(raw: Any, path: str, issues: list[Issue]) -> PA:
    if not isinstance(raw, dict):
        raise StructuralError(f"Expected object at {path}")
    events_raw = raw.get("events") or []
    if not isinstance(events_raw, list):
        raise StructuralError(f"Expected array at {path}.events")
    events = [_parse_event(ev, f"{path}.events[{i}]", issues) for i, ev in enumerate(events_raw)]

    # Upstream may list an unknown result (e.g. '' or SH_E): record it, keep the PA.
    result = raw.get("result")
    if result not in RESULT_CODES:
        issues.append(Issue("warning", "unknown_result_code", {"path": f"{path}.result", "result": result}))

    return PA(
        inning=_to_opt_int(raw.get("inning")),
        pa_round=_to_opt_int(raw.get("paRound")),
        pa_order=_to_opt_int(raw.get("paOrder")),
        is_ph=raw.get("isPH"),
        batter_name=raw.get("batterName"),
        batter_hand=raw.get("batterHand"),
        pitcher_name=raw.get("pitcherName"),
        pitcher_hand=raw.get("pitcherHand"),
        catcher_name=raw.get("catcherName"),
        fielder_names=list(raw.get("fielderNames") or []),
        outs=_to_opt_int(raw.get("outs")),
        bases=_to_opt_int(raw.get("bases")),
        balls=_to_opt_int(raw.get("balls")),
        strikes=_to_opt_int(raw.get("strikes")),
        away_score=_to_opt_int(raw.get("awayScores")),
        home_score=_to_opt_int(raw.get("homeScores")),
        end_outs=_to_opt_int(raw.get("endOuts")),
        end_bases=_to_opt_int(raw.get("endBases")),
        end_away_score=_to_opt_int(raw.get("endAwayScores")),
        end_home_score=_to_opt_int(raw.get("endHomeScores")),
        result=result,
        rbi=_to_opt_int(raw.get("RBI")),
        location_code=raw.get("locationCode"),
        trajectory=raw.get("trajectory"),
        hardness=raw.get("hardness"),
        home_we=_to_decimal(raw.get("homeWE"), f"{path}.homeWE"),
        re=_to_decimal(raw.get("RE"), f"{path}.RE"),
        wpa=_to_decimal(raw.get("WPA"), f"{path}.WPA"),
        re24=_to_decimal(raw.get("RE24"), f"{path}.RE24"),
        events=events,
    )


def _parse_side(raw: dict[str, Any], prefix: str, issues: list[Issue]) -> TeamSide:
    scores = [_to_int(s) for s in _require_list(raw, f"{prefix}Scores")]
    batting_raw = _require_list(raw, f"{prefix}BatterBox")
    pitching_raw = _require_list(raw, f"{prefix}PitcherBox")
    pa_raw = _require_list(raw, f"{prefix}PAList")
    return TeamSide(
        team_id=str(_require(raw, f"{prefix}TeamId", "")),
        team=str(_require(raw, f"{prefix}Team", "")),
        line=scores,
        batting=[_parse_batter(b) for b in batting_raw],
        pitching=[_parse_pitcher(p) for p in pitching_raw],
        pas=[_parse_pa(pa, f"{prefix}PAList[{i}]", issues) for i, pa in enumerate(pa_raw)],
    )


def parse_game(raw: dict[str, Any], kind: str) -> tuple[Game, list[Issue]]:
    """Parse a single Rebas game JSON dict into a Game and list of Issues.

    Raises StructuralError for structural problems (the game is rejected);
    data oddities are returned as warning Issues instead.
    """
    season_id = str(_require(raw, "seasonId", ""))
    m = _SEASON_RE.match(season_id)
    if not m:
        raise StructuralError(f"Invalid seasonId format at seasonId: {season_id!r}")

    seq = _require(raw, "seq", "")
    if isinstance(seq, bool) or not isinstance(seq, int):
        raise StructuralError(f"Expected int at seq: {seq!r}")

    issues: list[Issue] = []
    try:
        game = Game(
            season=int(m.group(1)),
            kind=kind,
            seq=seq,
            date=_parse_date(_require(raw, "date", ""), "date"),
            stadium=str(_require(raw, "stadium", "")),
            away=_parse_side(raw, "away", issues),
            home=_parse_side(raw, "home", issues),
        )
    except (TypeError, ValueError) as exc:
        # A non-numeric value where an int is required (box score, scores, PA fields).
        raise StructuralError(f"Invalid numeric value: {exc}") from exc
    return game, issues
