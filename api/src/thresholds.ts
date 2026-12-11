// Turns minPA / minIP into whole numbers before they reach a query.
//
// stats.batting_season.pa and stats.pitching_season.ip_outs are int, so
// PostgreSQL types a compared parameter as integer and rejects 9.3 with
// "invalid input syntax for type integer". The thresholds are often
// fractional: the default min_pa is team games x 3.1 (9.3 for a 3-game
// series), and users may pass minIP=10.1. Since the columns only hold whole
// numbers, "pa >= 9.3" and "pa >= 10" select the same rows.

// Whole plate appearances needed: pa >= minPA  <=>  pa >= ceil(minPA).
export function minPlateAppearances(minPA: number): number {
  return Math.ceil(minPA);
}

// Whole outs needed for minIP innings. minIP is a plain decimal of innings
// (10.1 is 10.1 innings = 30.3 outs, so 31), not the 10.1 = 10 1/3 box-score
// notation. The epsilon absorbs float error such as 3.0000000000000004 * 3 =
// 9.000000000000002, which would otherwise demand a 10th out.
export function minOutsFromInnings(minIP: number): number {
  return Math.max(0, Math.ceil(minIP * 3 - 1e-9));
}
