"""Pitch location -> zone number, from the pitcher's view.

Upstream coordinates put the strike-zone centre at (0, 0), with x growing to
the pitcher's right and y upward, in units of about 0.5 cm. The zone is
x in [-50, 50], y in [-60, 60] (edges included) and is cut into exact thirds:

     1 | 2 | 3        y > 20
    ---+---+---
     4 | 5 | 6        -20 <= y <= 20
    ---+---+---
     7 | 8 | 9        y < -20

  x < -50/3   |x| <= 50/3   x > 50/3

A point on an internal cut line belongs to the middle column / row. Outside
the zone there are four quadrants split at x = 0 and y = 0, where x >= 0 is
right and y >= 0 is upper: 11 upper-left, 12 upper-right, 13 lower-left,
14 lower-right.

This is the single definition of the zones; stats.zone_split is built by
calling it (see refresh.py) rather than repeating the cut points in SQL.
"""

from __future__ import annotations

from decimal import Decimal

HALF_WIDTH = 50
HALF_HEIGHT = 60
# Thirds of the zone. The column cut is 50/3, which no Decimal or float
# represents exactly, so columns are compared as 3x against 50 instead.
ROW_CUT = 20


def zone_of(x: Decimal | None, y: Decimal | None) -> int | None:
    """Zone 1-9 inside the strike zone, 11-14 outside, None without a location."""
    if x is None or y is None:
        return None
    if abs(x) <= HALF_WIDTH and abs(y) <= HALF_HEIGHT:
        if 3 * x < -HALF_WIDTH:
            col = 1
        elif 3 * x > HALF_WIDTH:
            col = 3
        else:
            col = 2
        if y > ROW_CUT:
            row = 1
        elif y < -ROW_CUT:
            row = 3
        else:
            row = 2
        return (row - 1) * 3 + col
    if y >= 0:
        return 12 if x >= 0 else 11
    return 14 if x >= 0 else 13
