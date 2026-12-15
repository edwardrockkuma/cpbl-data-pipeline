import { describe, expect, it } from "vitest";
import type { Kind } from "../src/params.js";
import {
  percentileRank,
  percentileService,
  type BattingLine,
  type PitchingLine,
  type StatsRepository,
} from "../src/services/percentileService.js";

describe("percentileRank", () => {
  const POOL = [0.3, 0.35, 0.4, 0.45];

  it("ranks a value inside the pool, counting ties as half", () => {
    expect(percentileRank(0.4, POOL, false)).toBe(62); // worse 2, ties 1 -> 2.5/4
  });
  it("reverses the direction when lower is better", () => {
    expect(percentileRank(0.4, POOL, true)).toBe(37); // worse 1 (0.45), ties 1 -> 1.5/4
  });
  it("caps the best value at 99 and floors the worst at 0", () => {
    expect(percentileRank(0.5, POOL, false)).toBe(99);
    expect(percentileRank(0.2, POOL, false)).toBe(0);
  });
  it("returns null for a null value or a pool with no values", () => {
    expect(percentileRank(null, POOL, false)).toBeNull();
    expect(percentileRank(0.3, [], false)).toBeNull();
    expect(percentileRank(0.3, [null, null], false)).toBeNull();
  });
  it("ignores null pool entries", () => {
    expect(percentileRank(0.3, [null, 0.3], false)).toBe(50);
  });
});

const batter = (pa: number, woba: number, kPct: number): BattingLine => ({
  pa,
  woba,
  kPct,
  obp: 0.3,
  slg: 0.3,
  iso: 0.3,
  bbPct: 0.3,
  babip: null,
});
const pitcher = (ipOuts: number, fip: number): PitchingLine => ({
  ipOuts,
  fip,
  era: 3.0,
  whip: 3.0,
  kPct: 3.0,
  bbPct: 3.0,
});

const BATTERS: Record<string, BattingLine> = {
  B1: batter(20, 0.3, 0.1),
  B2: batter(20, 0.35, 0.15),
  B3: batter(20, 0.4, 0.2),
  B4: batter(20, 0.45, 0.25),
  B5: batter(5, 0.5, 0.3),
  TW: batter(5, 0.3, 0.1),
};
const PITCHERS: Record<string, PitchingLine> = {
  P1: pitcher(30, 3.0),
  P2: pitcher(30, 4.0),
  TW: pitcher(8, 3.5),
};
const PLAYERS = ["B1", "B2", "B3", "B4", "B5", "P1", "P2", "TW", "N1"];

function fakeRepo() {
  const calls: { minPa?: number; minOuts?: number } = {};
  const stats: StatsRepository = {
    playerName: async (id) => (PLAYERS.includes(id) ? `name-${id}` : null),
    seasonExists: async (season) => season === 2026,
    thresholds: async () => ({ minPA: 9.3, minIP: 3 }),
    battingLine: async (id) => BATTERS[id] ?? null,
    pitchingLine: async (id) => PITCHERS[id] ?? null,
    battingPool: async (_s, _k: Kind, minPa) => {
      calls.minPa = minPa;
      return Object.values(BATTERS).filter((l) => l.pa >= minPa);
    },
    pitchingPool: async (_s, _k: Kind, minOuts) => {
      calls.minOuts = minOuts;
      return Object.values(PITCHERS).filter((l) => l.ipOuts >= minOuts);
    },
  };
  return { calls, service: percentileService({ stats }) };
}

async function dataFor(id: string) {
  const { calls, service } = fakeRepo();
  const data = await service.playerPercentiles(id, 2026, "regular");
  return { calls, data };
}

describe("percentileService.playerPercentiles", () => {
  it("rejects an unknown season with 400 UNKNOWN_SEASON", async () => {
    const { service } = fakeRepo();
    await expect(
      service.playerPercentiles("B3", 1999, "regular"),
    ).rejects.toMatchObject({
      statusCode: 400,
      code: "UNKNOWN_SEASON",
      message: "Season 1999 has no loaded games",
    });
  });

  it("rejects an unknown player in a known season with 404 NOT_FOUND", async () => {
    const { service } = fakeRepo();
    await expect(
      service.playerPercentiles("nobody", 2026, "regular"),
    ).rejects.toMatchObject({
      statusCode: 404,
      code: "NOT_FOUND",
      message: "Player nobody not found",
    });
  });

  it("ranks a qualified batter against the qualified pool", async () => {
    const { calls, data } = await dataFor("B3");
    expect(data.batting?.qualified).toBe(true);
    expect(data.batting?.poolSize).toBe(4);
    expect(data.batting?.metrics.woba).toEqual({ value: 0.4, percentile: 62 });
    expect(data.batting?.metrics.kPct).toEqual({ value: 0.2, percentile: 37 }); // lower is better
    expect(data.pitching).toBeNull();
    expect(calls.minPa).toBe(10);
  });

  it("still ranks a non-qualified batter against the qualified pool", async () => {
    const { data } = await dataFor("B5");
    expect(data.batting?.qualified).toBe(false);
    expect(data.batting?.poolSize).toBe(4);
    expect(data.batting?.metrics.woba.percentile).toBe(99);
    expect(data.batting?.metrics.kPct.percentile).toBe(0);
  });

  it("keeps a null metric as null value and null percentile", async () => {
    const { data } = await dataFor("B3");
    expect(data.batting?.metrics.babip).toEqual({
      value: null,
      percentile: null,
    });
  });

  it("returns both sections for a two-way player", async () => {
    const { calls, data } = await dataFor("TW");
    expect(data.batting?.qualified).toBe(false);
    expect(data.pitching?.qualified).toBe(false);
    expect(data.pitching?.poolSize).toBe(2);
    expect(data.pitching?.metrics.fip.percentile).toBe(50);
    expect(calls.minOuts).toBe(9);
  });

  it("returns null sections for a player with no lines", async () => {
    const { data } = await dataFor("N1");
    expect(data.batting).toBeNull();
    expect(data.pitching).toBeNull();
  });

  it("describes the formula in method", async () => {
    const { data } = await dataFor("B3");
    expect(data.method).toContain(
      "floor(100 x (players worse + 0.5 x ties) / pool players with a value for that metric)",
    );
  });
});
