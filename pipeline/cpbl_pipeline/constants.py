"""Shared project constants."""

ATTRIBUTION = (
    "Data: Rebas Open Data (https://github.com/rebas-tw/rebas.tw-open-data), ODC-By 1.0"
)
UPSTREAM_REPO = "rebas-tw/rebas.tw-open-data"

RESULT_CODES = frozenset({
    "1B",
    "2B",
    "3B",
    "HR",
    "IHR",
    "SO",
    "uBB",
    "IBB",
    "HBP",
    "GO",
    "FO",
    "FC",
    "E",
    "SH",
    "SF",
    "GIDP",
    "DP",
    "TP",
    "IH",
    "IR",
    "ID",
    "IGNORE",
})

PITCH_CODES = frozenset({
    "S",
    "SW",
    "B",
    "F",
    "FT",
    "FOUL_BUNT",
    "TRY_BUNT",
    "BUNT",
    "H",
})

# Pitch codes where the batter swung, and the subset where he missed.
# TRY_BUNT is a bunt attempt that missed, so it is a whiff like SW.
SWING_CODES = frozenset({"SW", "F", "FT", "H", "FOUL_BUNT", "TRY_BUNT", "BUNT"})
WHIFF_CODES = frozenset({"SW", "TRY_BUNT"})

PITCH_TYPES = frozenset({
    "FF",
    "SI",
    "FC",
    "KN",
    "SL",
    "CU",
    "CH",
    "FO",
    "FS",
    "EP",
})

EVENT_TYPES = frozenset({
    "PITCH",
    "SUB",
    "BASE",
    "NO_PITCH",
})

# Result code -> counting fields a plate appearance with that result adds to.
# PA is included for every code except IGNORE and the empty string. Codes absent from this table
# (unknown codes) count toward PA only; see `counting_fields`.
# 2B / 3B are counted from the codes `2B` / `3B` only (they also add to H).
# Box-score BB includes IBB; HBP is separate.
_AB_CODES = (
    "1B 2B 3B HR IHR SO GO FO FC E GIDP DP TP GIDP_E".split()
)
_EXTRA_FIELDS: dict[str, tuple[str, ...]] = {
    "1B": ("H",),
    "2B": ("H", "2B"),
    "3B": ("H", "3B"),
    "HR": ("H", "HR"),
    "IHR": ("H", "HR"),
    "uBB": ("BB",),
    "IBB": ("BB", "IBB"),
    "HBP": ("HBP",),
    "SO": ("SO",),
    "SH": ("SH",),
    "SH_E": ("SH",),
    "SH_FC": ("SH",),
    "SF": ("SF",),
    "SF_E": ("SF",),
}
_NO_STAT_CODES = ("IH", "IR", "ID")  # PA only (no AB, no other field)

RESULT_COUNTING: dict[str, frozenset[str]] = {}
for _code in (
    set(_AB_CODES) | set(_EXTRA_FIELDS) | set(_NO_STAT_CODES)
):
    _fields = {"PA"}
    if _code in _AB_CODES:
        _fields.add("AB")
    _fields.update(_EXTRA_FIELDS.get(_code, ()))
    RESULT_COUNTING[_code] = frozenset(_fields)
# '' is an unfinished PA record (real data: a runner made the 3rd out, so the
# batter never completed a PA), so like IGNORE it counts nowhere.
RESULT_COUNTING["IGNORE"] = frozenset()
RESULT_COUNTING[""] = frozenset()
del _code, _fields


def counting_fields(result: str | None) -> frozenset[str]:
    """Fields a PA with this result adds to; unknown codes add to PA only."""
    if result is None:
        return frozenset({"PA"})
    return RESULT_COUNTING.get(result, frozenset({"PA"}))
