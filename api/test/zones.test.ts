import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { zoneOf } from "../src/zones.js";

// Shared with the pipeline's zone_of test (pipeline/tests/test_zones.py), so
// the Python and TypeScript zone definitions are held to the same vectors.
type ZoneCase = { group: string; x: string | null; y: string | null; zone: number | null };
const { cases } = JSON.parse(
  readFileSync(new URL("../../testdata/zone_cases.json", import.meta.url), "utf8"),
) as { cases: ZoneCase[] }; // a fixture committed in this repo, not outside input; a malformed case fails its own test

// "a/b" is a fraction (50/3); anything else a decimal string.
function coord(value: string | null): number | null {
  if (value === null) return null;
  const [num, den] = value.split("/");
  return den === undefined ? Number(num) : Number(num) / Number(den);
}

describe("zoneOf", () => {
  it("loads the shared cases", () => {
    expect(cases.length).toBeGreaterThanOrEqual(30);
  });

  it.each(cases.map((c) => [`${c.group}: (${c.x}, ${c.y})`, c] as const))("%s", (_name, c) => {
    expect(zoneOf(coord(c.x), coord(c.y))).toBe(c.zone);
  });
});
