import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type { FastifyInstance } from "fastify";
import type { Kysely } from "kysely";
import { buildApp } from "../src/app.js";
import { createDb, type Database } from "../src/db.js";
import { BATTING_ZEROS, resetTestDb, TEST_DATABASE_URL, type TestDb } from "./helpers.js";

let testDb: TestDb;
let db: Kysely<Database>;
let app: FastifyInstance;

// 2026 regular: team_games 3 -> min_pa 9.3 (10 whole PA).
//   batter  pa   woba   k_pct
//   B1      20   0.30   0.10
//   B2      20   0.35   0.15
//   B3      20   0.40   0.20
//   B4      20   0.45   0.25
//   B5       5   0.50   0.30   (below the threshold)
// 2025 regular has one batter, X1, and no stats.qualified row.
beforeAll(async () => {
  testDb = await resetTestDb();
  const asset = await testDb.insertAsset({
    releaseTag: "v0.1.1-2026",
    assetName: "CPBL-2026-OpenData.zip",
    publishedAt: "2026-11-01T00:00:00Z",
  });
  for (const season of [2025, 2026]) {
    await testDb.insertGame({
      season, kind: "regular", seq: 1, sourceAssetId: asset, sourcePublishedAt: "2026-11-01T00:00:00Z",
    });
  }
  await testDb.insertRow("stats.qualified", { season: 2026, kind: "regular", team_games: 3 });

  for (const [id, pa, woba, kPct] of [
    ["B1", 20, 0.3, 0.1],
    ["B2", 20, 0.35, 0.15],
    ["B3", 20, 0.4, 0.2],
    ["B4", 20, 0.45, 0.25],
    ["B5", 5, 0.5, 0.3],
  ] as const) {
    await testDb.insertRow("core.player", { player_id: id, name: `Batter ${id}` });
    await testDb.insertRow("stats.batting_season", {
      ...BATTING_ZEROS, season: 2026, kind: "regular", player_id: id, pa, woba, k_pct: kPct,
    });
  }
  await testDb.insertRow("core.player", { player_id: "X1", name: "Batter X1" });
  await testDb.insertRow("stats.batting_season", {
    ...BATTING_ZEROS, season: 2025, kind: "regular", player_id: "X1", pa: 1, woba: 0.3, k_pct: 0.1,
  });

  db = createDb(TEST_DATABASE_URL);
  app = buildApp({ db });
  await app.ready();
});

afterAll(async () => {
  await app?.close();
  await db?.destroy();
  await testDb?.close();
});

const get = (url: string) => app.inject({ method: "GET", url });

describe("GET /players/:playerId/percentiles", () => {
  it("ranks a qualified batter against the qualified pool", async () => {
    const res = await get("/players/B3/percentiles?season=2026");
    expect(res.statusCode).toBe(200);
    const body = res.json();
    expect(body.attribution).toBeTruthy();
    expect(body.data.batting.metrics.woba).toEqual({ value: 0.4, percentile: 62 });
    expect(body.data.batting.metrics.kPct.percentile).toBe(37);
    expect(body.data.pitching).toBeNull();
  });

  it("ranks a player below the threshold but flags qualified false", async () => {
    const body = (await get("/players/B5/percentiles?season=2026")).json();
    expect(body.data.batting.qualified).toBe(false);
    expect(body.data.batting.poolSize).toBe(4);
  });

  it("returns 404 NOT_FOUND for an unknown player", async () => {
    const res = await get("/players/NOPE/percentiles?season=2026");
    expect(res.statusCode).toBe(404);
    expect(res.json().error.code).toBe("NOT_FOUND");
  });

  it("returns 400 UNKNOWN_SEASON for a season with no games", async () => {
    const res = await get("/players/B3/percentiles?season=2019");
    expect(res.statusCode).toBe(400);
    expect(res.json().error.code).toBe("UNKNOWN_SEASON");
  });

  it("treats everyone as qualified when the season has no threshold row", async () => {
    const res = await get("/players/X1/percentiles?season=2025");
    expect(res.statusCode).toBe(200);
    const { batting } = res.json().data;
    expect(batting.qualified).toBe(true);
    expect(batting.poolSize).toBe(1);
  });

  it("rejects a playerId outside the allowed pattern", async () => {
    expect((await get("/players/a%20b/percentiles?season=2026")).statusCode).toBe(400);
  });

  it("rejects unknown query parameters and kinds", async () => {
    expect((await get("/players/B3/percentiles?seasn=2026")).statusCode).toBe(400);
    expect((await get("/players/B3/percentiles?season=2026&kind=playoff")).statusCode).toBe(400);
  });
});
