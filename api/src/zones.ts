// Pitch location -> zone number, from the pitcher's view.
//
// A port of zone_of in pipeline/cpbl_pipeline/stats/zones.py, which is the
// source of truth (stats.zone_split is built from it). Both are tested
// against the same vectors in testdata/zone_cases.json.
//
// Upstream coordinates put the strike-zone centre at (0, 0), x growing to
// the pitcher's right and y upward, in units of about 0.5 cm. The zone is
// x in [-50, 50], y in [-60, 60] (edges included), cut into exact thirds:
//
//      1 | 2 | 3        y > 20
//     ---+---+---
//      4 | 5 | 6        -20 <= y <= 20
//     ---+---+---
//      7 | 8 | 9        y < -20
//
//   x < -50/3   |x| <= 50/3   x > 50/3
//
// A point on an internal cut line belongs to the middle column / row.
// Outside the zone: quadrants split at x = 0 and y = 0, where x >= 0 is right
// and y >= 0 is upper: 11 upper-left, 12 upper-right, 13 lower-left,
// 14 lower-right.

const HALF_WIDTH = 50;
const HALF_HEIGHT = 60;
const ROW_CUT = 20;

export function zoneOf(x: number | null, y: number | null): number | null {
  if (x === null || y === null) return null;
  if (Math.abs(x) <= HALF_WIDTH && Math.abs(y) <= HALF_HEIGHT) {
    // Columns are compared as 3x against 50, like the Python version, since
    // 50/3 has no exact representation. Coordinates arrive from numeric
    // columns with two decimals, far from where float rounding could matter.
    const col = 3 * x < -HALF_WIDTH ? 1 : 3 * x > HALF_WIDTH ? 3 : 2;
    const row = y > ROW_CUT ? 1 : y < -ROW_CUT ? 3 : 2;
    return (row - 1) * 3 + col;
  }
  if (y >= 0) return x >= 0 ? 12 : 11;
  return x >= 0 ? 14 : 13;
}
