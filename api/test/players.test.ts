import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type { FastifyInstance } from "fastify";
import type { Kysely } from "kysely";
import { buildApp } from "../src/app.js";
import { createDb, type Database } from "../src/db.js";
import { BATTING_ZEROS, PITCHING_ZEROS, resetTestDb, TEST_DATABASE_URL, type TestDb } from "./helpers.js";

let testDb: TestDb;
let db: Kysely<Database>;
let app: FastifyInstance;

// Players:
//   A1  renamed once; batted in 2025 and 2026, pitched in 2025 only
//   P1  pitcher with a 2026 arsenal (3 pitch types) and 13 zone rows
//   N1  exists in core.player with no stats at all
beforeAll(async () => {
  testDb = await resetTestDb();
  const asset = await testDb.insertAsset({
    releaseTag: "v0.1.1-2026",
    assetName: "CPBL-2026-OpenData.zip",
    publishedAt: "2026-11-01T00:00:00Z",
  });
  const game2025 = await testDb.insertGame({
    season: 2025, kind: "regular", seq: 1, sourceAssetId: asset, sourcePublishedAt: "2026-11-01T00:00:00Z",
  });
  const game2026 = await testDb.insertGame({
    season: 2026, kind: "regular", seq: 1, sourceAssetId: asset, sourcePublishedAt: "2026-11-01T00:00:00Z",
  });

  await testDb.insertRow("core.player", { player_id: "A1", name: "New Name" });
  await testDb.insertRow("core.player_name", { player_id: "A1", name: "New Name", first_seen_game_id: game2026 });
  await testDb.insertRow("core.player_name", { player_id: "A1", name: "Old Name", first_seen_game_id: game2025 });
  await testDb.insertRow("stats.batting_season", {
    ...BATTING_ZEROS, season: 2025, kind: "regular", player_id: "A1", pa: 50, bb: 6, ibb: 1, bb_pct: 0.1,
  });
  await testDb.insertRow("stats.batting_season", {
    ...BATTING_ZEROS, season: 2026, kind: "regular", player_id: "A1", pa: 400, bb: 40, ibb: 4, bb_pct: 0.09, woba: 0.38,
  });
  await testDb.insertRow("stats.pitching_season", {
    ...PITCHING_ZEROS, season: 2025, kind: "regular", player_id: "A1", ip_outs: 3, ip: 1, bf: 4,
  });

  await testDb.insertRow("core.player", { player_id: "P1", name: "Pitcher One" });
  for (const [pitchType, pitches, usage] of [
    ["FF", 50, 0.5],
    ["SL", 30, 0.3],
    ["CH", 20, 0.2],
  ] as const) {
    await testDb.insertRow("stats.pitch_arsenal", {
      season: 2026, kind: "regular", player_id: "P1", pitch_type: pitchType, pitches,
      usage_pct: usage, avg_velo: null, max_velo: null, swings: 10, whiffs: 3, whiff_pct: 0.3,
    });
  }
  for (const zone of [1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14]) {
    await testDb.insertRow("stats.zone_split", {
      season: 2026, kind: "regular", player_id: "P1", role: "pitcher", zone, pitches: zone, swings: 1, whiffs: 0,
    });
  }

  await testDb.insertRow("core.player", { player_id: "N1", name: "No Stats" });

  db = createDb(TEST_DATABASE_URL);
  app = buildApp({ db });
  await app.ready();
});

afterAll(async () => {
  await app?.close();
  await db?.destroy();
  await testDb?.close();
});

describe("players", () => {
  it("player not found returns 404", async () => {
    for (const url of [
      "/players/NOPE",
      "/players/NOPE?season=2026",
      "/players/NOPE/arsenal?season=2026",
      "/players/NOPE/zones?season=2026&role=pitcher",
    ]) {
      const res = await app.inject({ method: "GET", url });
      expect(res.statusCode, url).toBe(404);
      expect(res.json(), url).toEqual({ error: { code: "NOT_FOUND", message: "Player NOPE not found" } });
    }
    // An id outside the allowed pattern never reaches the database.
    const bad = await app.inject({ method: "GET", url: "/players/a%20b" });
    expect(bad.statusCode).toBe(400);
    expect(bad.json().error.code).toBe("BAD_REQUEST");
  });
});

describe("player detail", () => {
  it("player returns name history and the latest season's lines", async () => {
    const res = await app.inject({ method: "GET", url: "/players/A1" });
    expect(res.statusCode).toBe(200);
    const { data } = res.json();
    expect(data).toMatchObject({
      playerId: "A1",
      name: "New Name",
      names: [
        { name: "Old Name", firstSeenSeason: 2025 },
        { name: "New Name", firstSeenSeason: 2026 },
      ],
      season: 2026,
      kind: "regular",
      pitching: null,
    });
    expect(data.batting).toMatchObject({ pa: 400, bb: 40, ibb: 4, bbPct: 0.09, woba: 0.38, kPct: null });

    // An explicit season picks that season's lines, both sides present.
    const y2025 = (await app.inject({ method: "GET", url: "/players/A1?season=2025" })).json().data;
    expect(y2025.season).toBe(2025);
    expect(y2025.batting).toMatchObject({ pa: 50, bbPct: 0.1 });
    expect(y2025.pitching).toMatchObject({ ipOuts: 3, ip: 1, bf: 4 });

    const unknown = await app.inject({ method: "GET", url: "/players/A1?season=2019" });
    expect(unknown.statusCode).toBe(400);
    expect(unknown.json().error.code).toBe("UNKNOWN_SEASON");

    // A player without stats is still a player: 200 with null lines.
    const none = (await app.inject({ method: "GET", url: "/players/N1" })).json().data;
    expect(none).toMatchObject({ playerId: "N1", season: null, batting: null, pitching: null, names: [] });
  });
});

describe("arsenal and zones", () => {
  it("arsenal returns usage summing to 1", async () => {
    const res = await app.inject({ method: "GET", url: "/players/P1/arsenal?season=2026" });
    expect(res.statusCode).toBe(200);
    const { data } = res.json();
    expect(data.map((r: { pitchType: string }) => r.pitchType)).toEqual(["FF", "SL", "CH"]);
    expect(data[0]).toEqual({
      pitchType: "FF", pitches: 50, usagePct: 0.5, avgVelo: null, maxVelo: null,
      swings: 10, whiffs: 3, whiffPct: 0.3,
    });
    const total = data.reduce((sum: number, r: { usagePct: number }) => sum + r.usagePct, 0);
    expect(total).toBeCloseTo(1, 10);

    // An existing player without an arsenal: empty list, not 404.
    const empty = await app.inject({ method: "GET", url: "/players/N1/arsenal?season=2026" });
    expect(empty.statusCode).toBe(200);
    expect(empty.json().data).toEqual([]);

    const missingSeason = await app.inject({ method: "GET", url: "/players/P1/arsenal" });
    expect(missingSeason.statusCode).toBe(400);
    const unknown = await app.inject({ method: "GET", url: "/players/P1/arsenal?season=2019" });
    expect(unknown.json().error.code).toBe("UNKNOWN_SEASON");
  });

  it("zones returns 13 zones max", async () => {
    const res = await app.inject({ method: "GET", url: "/players/P1/zones?season=2026&role=pitcher" });
    expect(res.statusCode).toBe(200);
    const { data } = res.json();
    expect(data).toHaveLength(13);
    expect(data.map((r: { zone: number }) => r.zone)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14]);
    expect(data[4]).toEqual({ zone: 5, pitches: 5, swings: 1, whiffs: 0 });

    // P1 has no rows as a batter: empty list.
    const batter = await app.inject({ method: "GET", url: "/players/P1/zones?season=2026&role=batter" });
    expect(batter.statusCode).toBe(200);
    expect(batter.json().data).toEqual([]);

    for (const url of [
      "/players/P1/zones?season=2026",
      "/players/P1/zones?season=2026&role=catcher",
    ]) {
      const bad = await app.inject({ method: "GET", url });
      expect(bad.statusCode, url).toBe(400);
      expect(bad.json().error.code, url).toBe("BAD_REQUEST");
    }
  });
});
