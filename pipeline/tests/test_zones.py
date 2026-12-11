"""Tests for zone_of: pitch location -> zone number, pitcher's view.

Strike zone x in [-50, 50], y in [-60, 60], cut into exact thirds:
columns at x = -50/3 and 50/3, rows at y = 20 and -20. Inside zones are
numbered 1-9 row by row from the upper left; a point on an internal cut
line belongs to the middle column / row. Outside points fall in quadrants
split at x = 0 and y = 0 (x >= 0 is right, y >= 0 is upper):
11 upper-left, 12 upper-right, 13 lower-left, 14 lower-right.
"""

from decimal import Decimal as D
from fractions import Fraction

import pytest

from cpbl_pipeline.stats.zones import zone_of


def test_zone_of_center_is_5():
    assert zone_of(D("0"), D("0")) == 5


def test_zone_of_edges_inside():
    # The zone's outer edges belong to the zone.
    assert zone_of(D("50"), D("60")) == 3
    assert zone_of(D("-50"), D("60")) == 1
    assert zone_of(D("-50"), D("-60")) == 7
    assert zone_of(D("50"), D("-60")) == 9


@pytest.mark.parametrize(
    ("x", "y", "zone"),
    [
        # Exactly on the column cuts x = +-50/3: middle column.
        (Fraction(50, 3), D("0"), 5),
        (Fraction(-50, 3), D("0"), 5),
        # Just past them: outer columns.
        (D("16.67"), D("0"), 6),
        (D("-16.67"), D("0"), 4),
        (D("16.66"), D("0"), 5),
        # Exactly on the row cuts y = +-20: middle row.
        (D("0"), D("20"), 5),
        (D("0"), D("-20"), 5),
        (D("0"), D("20.01"), 2),
        (D("0"), D("-20.01"), 8),
        (D("-30"), D("40"), 1),
        (D("30"), D("-40"), 9),
    ],
)
def test_zone_of_internal_boundaries(x, y, zone):
    assert zone_of(x, y) == zone


def test_zone_of_outside_quadrants():
    assert zone_of(D("-60"), D("10")) == 11
    assert zone_of(D("60"), D("10")) == 12
    assert zone_of(D("-60"), D("-10")) == 13
    assert zone_of(D("60"), D("-10")) == 14
    assert zone_of(D("10"), D("70")) == 12  # above the zone, right of center
    assert zone_of(D("-10"), D("-70")) == 13
    assert zone_of(D("50.01"), D("0")) == 12  # just off the edge


def test_zone_of_outside_ties_at_axes():
    # x = 0 counts as right, y = 0 as upper.
    assert zone_of(D("0"), D("61")) == 12
    assert zone_of(D("0"), D("-61")) == 14
    assert zone_of(D("-51"), D("0")) == 11
    assert zone_of(D("51"), D("0")) == 12


def test_zone_of_null():
    assert zone_of(None, D("0")) is None
    assert zone_of(D("0"), None) is None
    assert zone_of(None, None) is None
