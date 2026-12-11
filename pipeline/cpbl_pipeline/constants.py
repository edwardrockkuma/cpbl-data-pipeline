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
