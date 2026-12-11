import { describe, expect, it } from "vitest";
import { minOutsFromInnings, minPlateAppearances } from "../src/thresholds.js";

describe("qualification thresholds", () => {
  it("minPA rounds up to whole plate appearances", () => {
    expect(minPlateAppearances(0)).toBe(0);
    expect(minPlateAppearances(0.5)).toBe(1);
    // A challenge series of 3 team games: 3 x 3.1 = 9.3, so 10 PA qualifies, 9 does not.
    expect(minPlateAppearances(9.3)).toBe(10);
    expect(minPlateAppearances(93)).toBe(93);
  });

  it("minIP converts decimal innings to whole outs, rounding up", () => {
    expect(minOutsFromInnings(0)).toBe(0);
    expect(minOutsFromInnings(0.5)).toBe(2); // 1.5 outs
    expect(minOutsFromInnings(30)).toBe(90);
    // A plain decimal, not baseball notation: 10.1 IP is 30.3 outs -> 31.
    expect(minOutsFromInnings(10.1)).toBe(31);
    expect(minOutsFromInnings(10 / 3)).toBe(10);
    // Float error just above a whole out does not add one: the next double
    // above 3 times 3 is 9.000000000000002, which must stay 9.
    expect(minOutsFromInnings(3.0000000000000004)).toBe(9);
  });
});
