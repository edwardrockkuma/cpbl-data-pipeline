"""Helpers for comparing our season stats with the official CPBL figures.

scripts/fetch_golden.py reads the official "全記錄查詢" tables
(https://www.cpbl.com.tw/stats/recordall) and turns them into the golden JSON
with these helpers; tests/test_golden.py matches the official players to ours
and compares (decision D6). Nothing here touches the network or the database.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

# Page decoration in front of a player's name: ▲ marks a non-active player.
_NAME_MARKERS = "▲"


@dataclass(frozen=True)
class RawRecordRow:
    """One row of the official record table, as read from the page's DOM.

    team is the logo link's title, name the span.name text, cells every
    non-sticky cell in column order. Text is as the browser returns it.
    """

    team: str
    name: str
    cells: list[str]


def _squash(text: str) -> str:
    return " ".join(text.split())


def assemble_record_rows(
    headers: list[str], rows: list[RawRecordRow]
) -> list[dict[str, str]]:
    """Rows of the official record table: {"team", "name", <header>: <cell text>}.

    Pure: scripts/fetch_golden.py reads the raw text with Playwright, this
    turns it into records, so the logic is tested without a browser.
    """
    labels = [_squash(h) for h in headers]
    records = []
    for row in rows:
        name = _squash(row.name).lstrip(_NAME_MARKERS).strip()
        if len(row.cells) != len(labels):
            # zip() alone would silently drop the extra cells; a redesign
            # that adds or removes a column must stop the script instead.
            raise ValueError(
                f"row for {name} has {len(row.cells)} cells, header has {len(labels)}"
            )
        records.append(
            {"team": _squash(row.team), "name": name}
            | dict(zip(labels, (_squash(c) for c in row.cells), strict=True))
        )
    return records


# Official column label -> (golden key, kind). Kinds: "int" a count, "paren"
# a count shown in parentheses (IBB, "（4）"), "ip" innings in the 6.2
# notation (kept as displayed, plus ip_outs), "rate" a displayed decimal.
# K% / BB% stay in percent units, as displayed (9.79 means 9.79%).
# Only columns we compare or need to explain a difference are kept.
BATTER_COLUMNS: dict[str, tuple[str, str]] = {
    "打席": ("pa", "int"),
    "打數": ("ab", "int"),
    "安打": ("h", "int"),
    "全壘打": ("hr", "int"),
    "四壞": ("bb", "int"),          # includes IBB
    "（故四）": ("ibb", "paren"),
    "死球": ("hbp", "int"),
    "被三振": ("so", "int"),
    "犧飛": ("sf", "int"),
    "打擊率": ("avg", "rate"),
    "上壘率": ("obp", "rate"),
    "長打率": ("slg", "rate"),
    "K%": ("k_pct", "rate"),
    "BB%": ("bb_pct", "rate"),
    "BABIP": ("babip", "rate"),
}

PITCHER_COLUMNS: dict[str, tuple[str, str]] = {
    "打席": ("bf", "int"),
    "投球局數": ("ip", "ip"),
    "被安打": ("h", "int"),
    "被全壘打": ("hr", "int"),
    "自責分": ("er", "int"),
    "四壞": ("bb", "int"),          # includes IBB
    "（故四）": ("ibb", "paren"),
    "死球": ("hb", "int"),
    "奪三振": ("so", "int"),
    "防禦率": ("era", "rate"),
    "每局被上壘率": ("whip", "rate"),
    "K%": ("k_pct", "rate"),
    "BB%": ("bb_pct", "rate"),
    "BABIP": ("babip", "rate"),
    "FIP": ("fip", "rate"),
}


def _ip_outs(text: str) -> int:
    """'133.1' -> 400: the digit after the point counts outs (0, 1 or 2)."""
    whole, _, outs = text.partition(".")
    if outs not in ("", "0", "1", "2"):
        raise ValueError(f"not an innings value: {text!r}")
    return int(whole) * 3 + int(outs or 0)


def to_golden(
    rows: list[dict[str, str]], columns: dict[str, tuple[str, str]]
) -> tuple[list[dict], dict[str, int]]:
    """Convert parsed table rows to golden records.

    Returns (records, decimals): each record has name, team and the keys of
    `columns` present in the row; decimals maps every rate key to the number
    of decimals the official table shows, so our values can be rounded the
    same way before comparing.
    """
    records: list[dict] = []
    decimals: dict[str, int] = {}
    for row in rows:
        record: dict = {"name": row["name"], "team": row["team"]}
        for label, (key, kind) in columns.items():
            if label not in row:
                continue
            text = row[label]
            if kind == "int":
                record[key] = int(text)
            elif kind == "paren":
                record[key] = int(text.strip("（）()"))
            elif kind == "ip":
                record[key] = text
                record["ip_outs"] = _ip_outs(text)
            else:
                record[key] = float(text)
                places = len(text.partition(".")[2])
                decimals[key] = max(decimals.get(key, 0), places)
        records.append(record)
    return records, decimals


# Official team name -> the team name in core.game (Rebas). Identical today;
# kept explicit so a renamed or new team fails loudly in match_players
# instead of silently leaving its players unmatched.
TEAM_NAMES: dict[str, str] = {
    "中信兄弟": "中信兄弟",
    "統一7-ELEVEn獅": "統一7-ELEVEn獅",
    "樂天桃猿": "樂天桃猿",
    "富邦悍將": "富邦悍將",
    "味全龍": "味全龍",
    "台鋼雄鷹": "台鋼雄鷹",
}


@dataclass(frozen=True)
class Candidate:
    """One of our players: every name they appeared under and every team
    they played for in the season (a traded player has two)."""

    player_id: str
    names: set[str] = field(default_factory=set)
    teams: set[str] = field(default_factory=set)


def match_players(
    official: list[dict], candidates: list[Candidate]
) -> tuple[list[tuple[dict, str]], list[tuple[dict, str]]]:
    """Match official records to our players by name + team.

    Official player ids differ from Rebas ids, so name + team is the key.
    Returns (matched, unmatched): matched pairs a record with our player_id;
    unmatched pairs a record with the reason (none found, or more than one
    candidate), so callers report them instead of dropping them. Raises
    KeyError for an official team name missing from TEAM_NAMES.
    """
    matched: list[tuple[dict, str]] = []
    unmatched: list[tuple[dict, str]] = []
    for record in official:
        team = TEAM_NAMES[record["team"]]
        found = sorted(
            c.player_id for c in candidates
            if record["name"] in c.names and team in c.teams
        )
        if len(found) == 1:
            matched.append((record, found[0]))
        elif not found:
            unmatched.append((record, "no player with this name and team"))
        else:
            unmatched.append(
                (record, f"{len(found)} players with this name and team: {', '.join(found)}")
            )
    return matched, unmatched


def round_half_up(value: float, decimals: int) -> float:
    """Round as a scoreboard does (halves up), not Python's half-to-even.

    Our rates are ratios of counts computed in floating point, so an exact
    half such as ERA 1.485 can arrive as 1.4849999999999999. The value is
    first cut to 9 decimals (far below any displayed place, far above float
    noise), which restores the half, then rounded half up.
    """
    exact = Decimal(repr(value)).quantize(Decimal("1e-9"), rounding=ROUND_HALF_UP)
    step = Decimal(1).scaleb(-decimals)
    return float(exact.quantize(step, rounding=ROUND_HALF_UP))
