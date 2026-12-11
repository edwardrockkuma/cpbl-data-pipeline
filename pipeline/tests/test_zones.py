"""Tests for zone_of: pitch location -> zone number, pitcher's view.

Strike zone x in [-50, 50], y in [-60, 60], cut into exact thirds:
columns at x = -50/3 and 50/3, rows at y = 20 and -20. Inside zones are
numbered 1-9 row by row from the upper left; a point on an internal cut
line belongs to the middle column / row. Outside points fall in quadrants
split at x = 0 and y = 0 (x >= 0 is right, y >= 0 is upper):
11 upper-left, 12 upper-right, 13 lower-left, 14 lower-right.

The cases live in testdata/zone_cases.json at the repo root, shared with the
API's zoneOf test (api/test/zones.test.ts), so the two implementations are
held to the same vectors and cannot drift apart.
"""

import json
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pytest

from cpbl_pipeline.stats.zones import zone_of

CASES_FILE = Path(__file__).resolve().parents[2] / "testdata" / "zone_cases.json"
CASES = json.loads(CASES_FILE.read_text(encoding="utf-8"))["cases"]


def _coord(value: str | None) -> Decimal | Fraction | None:
    # "a/b" is a fraction (50/3 has no exact decimal); anything else a decimal.
    if value is None:
        return None
    return Fraction(value) if "/" in value else Decimal(value)


def test_shared_cases_cover_every_group():
    groups = {c["group"] for c in CASES}
    assert groups == {
        "center",
        "outer edges inside",
        "internal boundaries",
        "outside quadrants",
        "outside ties at axes",
        "null",
    }


@pytest.mark.parametrize(
    "case", CASES, ids=[f"{c['group']}: ({c['x']}, {c['y']})" for c in CASES]
)
def test_zone_of_shared_cases(case):
    assert zone_of(_coord(case["x"]), _coord(case["y"])) == case["zone"]
