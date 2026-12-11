"""Reconcile plate appearances against box scores.

Every mismatch is a warning Issue (decision D4: record and continue).
"""

from __future__ import annotations

from collections import Counter

from cpbl_pipeline.constants import counting_fields
from cpbl_pipeline.model import Game, Issue
from cpbl_pipeline.players import ResolvedIds

_BATTER_FIELDS = (
    ("PA", "pa"), ("AB", "ab"), ("H", "h"), ("2B", "doubles"), ("3B", "triples"),
    ("HR", "hr"), ("BB", "bb"), ("IBB", "ibb"), ("HBP", "hbp"),
    ("SO", "so"), ("SH", "sh"), ("SF", "sf"),
)
_PITCHER_FIELDS = (
    ("BF", "bf"), ("NP", "np"), ("SO", "so"), ("BB", "bb"), ("HR", "hr"),
)


def _sides(game: Game):
    return (("away", game.away), ("home", game.home))


def _batter_issues(game: Game, ids: ResolvedIds) -> list[Issue]:
    issues: list[Issue] = []
    for side, team in _sides(game):
        counts: dict[str, Counter] = {}
        for pa in team.pas:
            pid = ids.batter(side, pa.batter_name)
            if pid is None:
                continue
            counts.setdefault(pid, Counter()).update(counting_fields(pa.result))
        for line in team.batting:
            got = counts.get(line.player_id, Counter())
            for field_name, attr in _BATTER_FIELDS:
                if got[field_name] != getattr(line, attr):
                    issues.append(Issue("warning", "batter_box_mismatch", {
                        "player_id": line.player_id,
                        "field": field_name,
                        "from_pa": got[field_name],
                        "from_box": getattr(line, attr),
                    }))
    return issues


def _pitcher_issues(game: Game, ids: ResolvedIds) -> list[Issue]:
    issues: list[Issue] = []
    for side, team in _sides(game):
        counts: dict[str, Counter] = {}
        for pa in team.pas:
            pid = ids.pitcher(side, pa.pitcher_name)
            if pid is not None:
                fields = counting_fields(pa.result)
                c = counts.setdefault(pid, Counter())
                if "PA" in fields:
                    c["BF"] += 1
                for f in ("SO", "BB", "HR"):
                    if f in fields:
                        c[f] += 1
            for event in pa.events:
                if event.type != "PITCH":
                    continue
                epid = ids.pitcher(side, event.pitcher_name or pa.pitcher_name)
                if epid is not None:
                    counts.setdefault(epid, Counter())["NP"] += 1
        # Pitchers sit on the fielding side: the opposite of the batting side.
        fielding = game.home if side == "away" else game.away
        for line in fielding.pitching:
            got = counts.get(line.player_id, Counter())
            for field_name, attr in _PITCHER_FIELDS:
                if got[field_name] != getattr(line, attr):
                    issues.append(Issue("warning", "pitcher_box_mismatch", {
                        "player_id": line.player_id,
                        "field": field_name,
                        "from_pa": got[field_name],
                        "from_box": getattr(line, attr),
                    }))
    return issues


def _score_issues(game: Game) -> list[Issue]:
    issues: list[Issue] = []
    for side, team in _sides(game):
        if not team.pas:
            continue
        last = team.pas[-1]
        # A side cannot score while the other bats, so its own last PA holds its final score.
        total = last.end_away_score if side == "away" else last.end_home_score
        if total is None:
            continue
        from_line = sum(team.line)
        if total != from_line:
            issues.append(Issue("warning", "score_mismatch", {
                "side": side, "from_pa": total, "from_line": from_line,
            }))
    return issues


def reconcile(game: Game, ids: ResolvedIds) -> list[Issue]:
    return _batter_issues(game, ids) + _pitcher_issues(game, ids) + _score_issues(game)
