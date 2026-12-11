"""Resolve player ids from names, using the game's own box scores.

Plate appearances and events only carry player names; ids exist only in box
score rows. A name is resolved against the box of the side it must belong to:
the batter against the batting side's batting box, the pitcher against the
fielding side's pitching box, and the catcher/fielders against the fielding
side's batting box first, then its pitching box.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

from cpbl_pipeline.model import Game, Issue, TeamSide

_AMBIGUOUS = object()  # marker: the same name appears twice in one box list


def _opposite(side: str) -> str:
    return "home" if side == "away" else "away"


def _index(rows: Iterable[tuple[str, str]]) -> dict[str, object]:
    """Map name -> player_id, or _AMBIGUOUS when the name appears more than once."""
    rows = list(rows)
    counts = Counter(name for _, name in rows)
    return {
        name: (pid if counts[name] == 1 else _AMBIGUOUS) for pid, name in rows
    }


class ResolvedIds:
    """Name -> player id lookups for one game. Unresolvable names give None."""

    def __init__(self, away: TeamSide, home: TeamSide) -> None:
        self._batting = {
            side: _index((b.player_id, b.name) for b in team.batting)
            for side, team in (("away", away), ("home", home))
        }
        self._pitching = {
            side: _index((p.player_id, p.name) for p in team.pitching)
            for side, team in (("away", away), ("home", home))
        }

    @staticmethod
    def _get(index: dict[str, object], name: str | None) -> str | None:
        found = index.get(name) if name is not None else None
        return None if found is None or found is _AMBIGUOUS else found  # type: ignore[return-value]

    def batter(self, side: str, name: str | None) -> str | None:
        """`side` is the batting side whose PAList the PA belongs to."""
        return self._get(self._batting[side], name)

    def pitcher(self, side: str, name: str | None) -> str | None:
        return self._get(self._pitching[_opposite(side)], name)

    def fielder(self, side: str, name: str | None) -> str | None:
        fielding = _opposite(side)
        # A name present in the batting box (even ambiguous) never falls through.
        if name in self._batting[fielding]:
            return self._get(self._batting[fielding], name)
        return self._get(self._pitching[fielding], name)

    def _status(self, kind: str, side: str, name: str) -> str:
        """Return 'ok', 'ambiguous' or 'unresolved' for a lookup."""
        if kind == "batter":
            indexes = [self._batting[side]]
        elif kind == "pitcher":
            indexes = [self._pitching[_opposite(side)]]
        else:
            fielding = _opposite(side)
            indexes = [self._batting[fielding], self._pitching[fielding]]
        for index in indexes:
            if name in index:
                return "ambiguous" if index[name] is _AMBIGUOUS else "ok"
        return "unresolved"


def _lookups(game: Game) -> Iterable[tuple[str, str, str]]:
    """Yield every (kind, batting side, name) the game's PAs ask for."""
    for side, team in (("away", game.away), ("home", game.home)):
        for pa in team.pas:
            yield "batter", side, pa.batter_name
            yield "pitcher", side, pa.pitcher_name
            yield "fielder", side, pa.catcher_name
            for name in pa.fielder_names:
                yield "fielder", side, name
            for event in pa.events:
                yield "pitcher", side, event.pitcher_name


def resolve_player_ids(game: Game) -> tuple[ResolvedIds, list[Issue]]:
    ids = ResolvedIds(game.away, game.home)
    issues: list[Issue] = []
    seen: set[tuple[str, str, str]] = set()
    for kind, side, name in _lookups(game):
        if name is None or (kind, side, name) in seen:
            continue
        seen.add((kind, side, name))
        status = ids._status(kind, side, name)
        if status == "ok":
            continue
        issues.append(
            Issue(
                "warning",
                f"{status}_player_name",
                {"name": name, "side": side, "lookup": kind},
            )
        )
    return ids, issues
