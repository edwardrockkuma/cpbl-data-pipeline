"""Parse and validate Rebas Open Data single-game JSON."""

from __future__ import annotations

import re
from dataclasses import fields, replace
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


# Documented counting fields of a box row: (JSON key, model attribute).
_BATTER_FIELDS = (
    ("PA", "pa"), ("AB", "ab"), ("R", "r"), ("H", "h"), ("2B", "doubles"),
    ("3B", "triples"), ("HR", "hr"), ("RBI", "rbi"), ("BB", "bb"), ("IBB", "ibb"),
    ("HBP", "hbp"), ("SO", "so"), ("SH", "sh"), ("SF", "sf"), ("GIDP", "gidp"),
    ("SB", "sb"), ("CS", "cs"), ("E", "e"),
)
_PITCHER_FIELDS = (
    ("IPOuts", "ip_outs"), ("NP", "np"), ("BF", "bf"), ("H", "h"), ("HR", "hr"),
    ("BB", "bb"), ("IBB", "ibb"), ("HB", "hb"), ("SO", "so"), ("R", "r"), ("ER", "er"),
)


def _box_row(
    raw: Any, path: str, fields: tuple[tuple[str, str], ...], issues: list[Issue]
) -> tuple[str, str, int | None, dict[str, int]]:
    """Validate a box row; return (player_id, name, order, counting values).

    A missing/empty playerId rejects the game. A missing/empty counting field
    becomes 0 (DB columns are NOT NULL DEFAULT 0) plus a missing_box_field warning.
    """
    if not isinstance(raw, dict):
        raise StructuralError(f"Expected object at {path}")
    player_id = raw.get("playerId")
    if player_id is None or player_id == "":
        raise StructuralError(f"Missing required field {path}.playerId")
    values: dict[str, int] = {}
    for key, attr in fields:
        value = raw.get(key)
        if value is None or value == "":
            issues.append(Issue("warning", "missing_box_field", {"path": path, "field": key}))
            values[attr] = 0
            continue
        try:
            values[attr] = int(value)
        except (TypeError, ValueError) as exc:
            raise StructuralError(f"Invalid number at {path}.{key}: {value!r}") from exc
    return str(player_id), str(raw.get("playerName", "")), _to_opt_int(raw.get("order")), values


def _parse_batter(raw: Any, path: str, issues: list[Issue]) -> BatterLine:
    player_id, name, order_no, v = _box_row(raw, path, _BATTER_FIELDS, issues)
    return BatterLine(player_id=player_id, name=name, order_no=order_no, **v)


def _parse_pitcher(raw: Any, path: str, issues: list[Issue]) -> PitcherLine:
    player_id, name, order_no, v = _box_row(raw, path, _PITCHER_FIELDS, issues)
    return PitcherLine(player_id=player_id, name=name, order_no=order_no, **v)


def _parse_runner(raw: Any, path: str) -> Runner:
    if not isinstance(raw, dict):
        raise StructuralError(f"Expected object at {path}")
    return Runner(
        type=raw.get("type"),
        runner_name=raw.get("runnerName"),
        is_out=raw.get("isOut"),
        scored=raw.get("scored"),
        is_rbi=raw.get("isRBI"),
        is_er=raw.get("isER"),
        er_pitcher_name=raw.get("ERPitcherName"),
    )


# Plausible pitch speeds in km/h, bounds included. The fastest pitch on record
# is about 169 km/h; real data has typos such as 1441 and 451 (D4: drop the
# value, keep the game, log a warning).
VELOCITY_MIN_KMH = Decimal(50)
VELOCITY_MAX_KMH = Decimal(170)


def _parse_event(raw: Any, path: str, issues: list[Issue]) -> Event:
    ev_type = _require(raw, "type", path)
    if ev_type not in EVENT_TYPES:
        raise StructuralError(f"Invalid event type at {path}.type: {ev_type!r}")

    pitch_code = raw.get("pitchCode")
    if ev_type == "PITCH" and pitch_code not in PITCH_CODES:
        raise StructuralError(f"Invalid pitchCode at {path}.pitchCode: {pitch_code!r}")

    pitch_type = raw.get("pitchType")
    if isinstance(pitch_type, str) and not pitch_type.strip():
        # '' (256 pitches in real data) means "not recorded", like an empty
        # velocity: NULL without an issue.
        pitch_type = None
    if pitch_type is not None and pitch_type not in PITCH_TYPES:
        issues.append(
            Issue("warning", "unknown_pitch_type", {"path": f"{path}.pitchType", "pitch_type": pitch_type})
        )

    runners_raw = raw.get("runners") or []
    if not isinstance(runners_raw, list):
        raise StructuralError(f"Expected array at {path}.runners")
    try:
        velocity = _to_decimal(raw.get("velocity"), f"{path}.velocity")
    except StructuralError:
        # Optional field, sometimes garbled upstream: keep the game, drop the value.
        velocity = None
        issues.append(Issue(
            "warning", "invalid_velocity",
            {"path": f"{path}.velocity", "value": raw.get("velocity")},
        ))
    # is_finite first: Decimal("NaN") parses, but ordering it raises.
    if velocity is not None and not (
        velocity.is_finite() and VELOCITY_MIN_KMH <= velocity <= VELOCITY_MAX_KMH
    ):
        issues.append(Issue(
            "warning", "invalid_velocity",
            {"path": f"{path}.velocity", "value": raw.get("velocity"),
             "reason": "out_of_range"},
        ))
        velocity = None
    return Event(
        type=ev_type,
        pitch_code=pitch_code,
        pitch_type=pitch_type,
        velocity=velocity,
        coord_x=_to_decimal(raw.get("coordX"), f"{path}.coordX"),
        coord_y=_to_decimal(raw.get("coordY"), f"{path}.coordY"),
        is_strike=raw.get("isStrike"),
        is_ball=raw.get("isBall"),
        in_play=raw.get("inPlay"),
        pitcher_name=raw.get("pitcherName"),
        runners=[_parse_runner(r, f"{path}.runners[{i}]") for i, r in enumerate(runners_raw)],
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


def _merge_duplicate_players(lines: list, box: str, issues: list[Issue]) -> list:
    """Collapse rows sharing a player_id; the box tables key on (game, side, player).

    Upstream sometimes lists a player twice. Rows are compared ignoring order_no.
    An identical copy is dropped (2024 G273: same pitcher, identical stats). A
    row with different numbers is summed into the first row, which keeps its
    order_no, so no real stats are lost. Either way it is reported.
    """
    kept: dict[str, Any] = {}
    for i, line in enumerate(lines):
        first = kept.get(line.player_id)
        if first is None:
            kept[line.player_id] = line
            continue
        identical = replace(first, order_no=None) == replace(line, order_no=None)
        if not identical:
            counting = {
                f.name: getattr(first, f.name) + getattr(line, f.name)
                for f in fields(first)
                if f.name not in ("player_id", "name", "order_no")
            }
            kept[line.player_id] = replace(first, **counting)
        issues.append(Issue("warning", "duplicate_box_row", {
            "path": f"{box}[{i}]", "player_id": line.player_id, "identical": identical,
        }))
    return list(kept.values())


def _parse_side(raw: dict[str, Any], prefix: str, issues: list[Issue]) -> TeamSide:
    scores = []
    for i, score in enumerate(_require_list(raw, f"{prefix}Scores")):
        try:
            scores.append(_to_int(score))
        except (TypeError, ValueError) as exc:
            raise StructuralError(f"Invalid number at {prefix}Scores[{i}]: {score!r}") from exc
    batting_raw = _require_list(raw, f"{prefix}BatterBox")
    pitching_raw = _require_list(raw, f"{prefix}PitcherBox")
    pa_raw = _require_list(raw, f"{prefix}PAList")
    return TeamSide(
        team_id=str(_require(raw, f"{prefix}TeamId", "")),
        team=str(_require(raw, f"{prefix}Team", "")),
        line=scores,
        batting=_merge_duplicate_players(
            [_parse_batter(b, f"{prefix}BatterBox[{i}]", issues) for i, b in enumerate(batting_raw)],
            f"{prefix}BatterBox", issues,
        ),
        pitching=_merge_duplicate_players(
            [_parse_pitcher(p, f"{prefix}PitcherBox[{i}]", issues) for i, p in enumerate(pitching_raw)],
            f"{prefix}PitcherBox", issues,
        ),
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
