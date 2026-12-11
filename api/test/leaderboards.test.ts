import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type { FastifyInstance } from "fastify";
import type { Kysely } from "kysely";
import { buildApp } from "../src/app.js";
import { createDb, type Database } from "../src/db.js";
import { BATTING_ZEROS, PITCHING_ZEROS, resetTestDb, TEST_DATABASE_URL, type TestDb } from "./helpers.js";

let testDb: TestDb;
let db: Kysely<Database>;
let app: FastifyInstance;

// 2026 regular season: four batters and three pitchers, hand-picked so each
// filter and sort has exactly one right answer.
//   batter  pa   woba
//   B1     100   0.400
//   B2      60   0.450   (best wOBA, too few PA for minPA=80)
//   B3     120   0.350
//   B4      90   null    (NULL sorts last in either order)
// stats.qualified 2026 regular: team_games 30 -> min_pa 93, min_ip 30.
beforeAll(async () => {
  testDb = await resetTestDb();
  const asset = await testDb.insertAsset({
    releaseTag: "v0.1.1-2026",
    assetName: "CPBL-2026-OpenData.zip",
    publishedAt: "2026-11-01T00:00:00Z",
  });
  await testDb.insertGame({
    season: 2026, kind: "regular", seq: 1, sourceAssetId: asset, sourcePublishedAt: "2026-11-01T00:00:00Z",
  });
  await testDb.insertRow("stats.qualified", { season: 2026, kind: "regular", team_games: 30 });

  for (const [id, name, pa, woba] of [
    ["B1", "Batter One", 100, 0.4],
    ["B2", "Batter Two", 60, 0.45],
    ["B3", "Batter Three", 120, 0.35],
    ["B4", "Batter Four", 90, null],
  ] as const) {
    await testDb.insertRow("core.player", { player_id: id, name });
    await testDb.insertRow("stats.batting_season", {
      ...BATTING_ZEROS, season: 2026, kind: "regular", player_id: id, pa, woba,
    });
  }

  //   pitcher  ip    fip
  //   P1       40    3.10
  //   P2       20    2.50   (below min_ip 30)
  //   P3       35    4.20
  for (const [id, name, ip, fip] of [
    ["P1", "Pitcher One", 40, 3.1],
    ["P2", "Pitcher Two", 20, 2.5],
    ["P3", "Pitcher Three", 35, 4.2],
  ] as const) {
    await testDb.insertRow("core.player", { player_id: id, name });
    await testDb.insertRow("stats.pitching_season", {
      ...PITCHING_ZEROS, season: 2026, kind: "regular", player_id: id, ip, ip_outs: ip * 3, fip,
    });
  }

  // 2026 challenge: team_games 3 gives fractional thresholds, min_pa 9.3 and
  // min_ip 3 (9 outs). C9 / Q8 sit just below them, C10 / Q9 just at or above.
  await testDb.insertRow("stats.qualified", { season: 2026, kind: "challenge", team_games: 3 });
  for (const [id, pa] of [["C9", 9], ["C10", 10]] as const) {
    await testDb.insertRow("core.player", { player_id: id, name: id });
    await testDb.insertRow("stats.batting_season", {
      ...BATTING_ZEROS, season: 2026, kind: "challenge", player_id: id, pa, woba: 0.3,
    });
  }
  for (const [id, outs] of [["Q8", 8], ["Q9", 9]] as const) {
    await testDb.insertRow("core.player", { player_id: id, name: id });
    await testDb.insertRow("stats.pitching_season", {
      ...PITCHING_ZEROS, season: 2026, kind: "challenge", player_id: id, ip_outs: outs, ip: outs / 3, fip: 3,
    });
  }

  db = createDb(TEST_DATABASE_URL);
  app = buildApp({ db });
  await app.ready();
});

afterAll(async () => {
  await app?.close();
  await db?.destroy();
  await testDb?.close();
});

const ids = (body: { data: { playerId: string }[] }) => body.data.map((r) => r.playerId);

describe("GET /leaderboards/batting", () => {
  it("batting leaderboard sorted by woba desc and filtered by minPA", async () => {
    const res = await app.inject({ method: "GET", url: "/leaderboards/batting?season=2026&minPA=80" });
    expect(res.statusCode).toBe(200);
    const body = res.json();
    expect(ids(body)).toEqual(["B1", "B3", "B4"]);
    expect(body.data[0]).toMatchObject({ playerId: "B1", name: "Batter One", pa: 100, woba: 0.4 });
    expect(body.data[2].woba).toBeNull();
  });
});

describe("qualified thresholds", () => {
  it("default minPA uses qualified threshold", async () => {
    // min_pa = 30 * 3.1 = 93: B4 (90 PA) and B2 (60 PA) drop out.
    const batting = await app.inject({ method: "GET", url: "/leaderboards/batting?season=2026" });
    expect(batting.statusCode).toBe(200);
    expect(ids(batting.json())).toEqual(["B1", "B3"]);

    // min_ip = 30: P2 (20 IP) drops out; FIP sorts ascending by default.
    const pitching = await app.inject({ method: "GET", url: "/leaderboards/pitching?season=2026" });
    expect(pitching.statusCode).toBe(200);
    const body = pitching.json();
    expect(ids(body)).toEqual(["P1", "P3"]);
    expect(body.data[0]).toMatchObject({ playerId: "P1", name: "Pitcher One", ip: 40, ipOuts: 120, fip: 3.1 });

    // An explicit minIP overrides the default.
    const all = await app.inject({ method: "GET", url: "/leaderboards/pitching?season=2026&minIP=0" });
    expect(ids(all.json())).toEqual(["P2", "P1", "P3"]);
  });
});

describe("bad query parameters", () => {
  it("sort outside whitelist returns 400", async () => {
    for (const url of [
      "/leaderboards/batting?season=2026&sort=hr",
      "/leaderboards/batting?season=2026&sort=woba%3BDROP%20TABLE%20core.player",
      "/leaderboards/pitching?season=2026&sort=woba",
    ]) {
      const res = await app.inject({ method: "GET", url });
      expect(res.statusCode, url).toBe(400);
      expect(res.json(), url).toEqual({ error: { code: "BAD_REQUEST", message: expect.any(String) } });
    }
  });

  it("negative minPA returns 400", async () => {
    for (const url of [
      "/leaderboards/batting?season=2026&minPA=-1",
      "/leaderboards/batting?season=2026&minPA=abc",
      "/leaderboards/pitching?season=2026&minIP=-0.5",
      "/leaderboards/batting?season=2026&limit=0",
      "/leaderboards/batting?season=2026&limit=201",
      "/leaderboards/batting?season=2026&order=up",
      "/leaderboards/batting?season=2026&kind=allstar",
      "/leaderboards/batting",
    ]) {
      const res = await app.inject({ method: "GET", url });
      expect(res.statusCode, url).toBe(400);
      expect(res.json(), url).toEqual({ error: { code: "BAD_REQUEST", message: expect.any(String) } });
    }
  });
});

describe("unknown season", () => {
  it("unknown season returns 400", async () => {
    // 2019 passes the schema (a plausible year) but has no games loaded.
    for (const url of [
      "/leaderboards/batting?season=2019",
      "/leaderboards/pitching?season=2019",
    ]) {
      const res = await app.inject({ method: "GET", url });
      expect(res.statusCode, url).toBe(400);
      expect(res.json(), url).toEqual({
        error: { code: "UNKNOWN_SEASON", message: "Season 2019 has no loaded games" },
      });
    }
    // Out of the schema's range: rejected before any query (an int4
    // overflow would otherwise reach PostgreSQL as an error).
    const huge = await app.inject({ method: "GET", url: "/leaderboards/batting?season=99999999999" });
    expect(huge.statusCode).toBe(400);
    expect(huge.json().error.code).toBe("BAD_REQUEST");
  });
});

describe("fractional thresholds", () => {
  it("default thresholds that are not whole numbers filter at the boundary", async () => {
    // min_pa 9.3: 9 PA is short, 10 PA qualifies.
    const batting = await app.inject({ method: "GET", url: "/leaderboards/batting?season=2026&kind=challenge" });
    expect(batting.statusCode).toBe(200);
    expect(ids(batting.json())).toEqual(["C10"]);

    // min_ip 3 = 9 outs: 8 outs is short, 9 outs qualifies.
    const pitching = await app.inject({ method: "GET", url: "/leaderboards/pitching?season=2026&kind=challenge" });
    expect(pitching.statusCode).toBe(200);
    expect(ids(pitching.json())).toEqual(["Q9"]);
  });

  it("non-integer minPA and minIP are accepted", async () => {
    const minPA = await app.inject({ method: "GET", url: "/leaderboards/batting?season=2026&minPA=0.5" });
    expect(minPA.statusCode).toBe(200);
    expect(ids(minPA.json())).toEqual(["B2", "B1", "B3", "B4"]);

    // 2.9 IP = 8.7 outs -> 9: Q8 out, Q9 in.
    const minIP = await app.inject({ method: "GET", url: "/leaderboards/pitching?season=2026&kind=challenge&minIP=2.9" });
    expect(minIP.statusCode).toBe(200);
    expect(ids(minIP.json())).toEqual(["Q9"]);

    const half = await app.inject({ method: "GET", url: "/leaderboards/pitching?season=2026&minIP=0.5" });
    expect(half.statusCode).toBe(200);
    expect(ids(half.json())).toEqual(["P2", "P1", "P3"]);
  });

  it("infinite or overflowing thresholds return 400", async () => {
    for (const url of [
      "/leaderboards/batting?season=2026&minPA=Infinity",
      "/leaderboards/batting?season=2026&minPA=1e309",
      "/leaderboards/batting?season=2026&minPA=10001",
      "/leaderboards/pitching?season=2026&minIP=Infinity",
      "/leaderboards/pitching?season=2026&minIP=1e309",
      // Ajv 8 coerces "Infinity" / "1e309" to Infinity and then skips its
      // range checks (they only run on finite numbers), so these pass the
      // schema; app.ts rejects non-finite numbers after validation.
      "/leaderboards/batting?season=2026&minPA=-Infinity",
      "/leaderboards/batting?season=Infinity",
      "/leaderboards/batting?season=2026&limit=Infinity",
      "/players/A1?season=1e309",
    ]) {
      const res = await app.inject({ method: "GET", url });
      expect(res.statusCode, url).toBe(400);
      expect(res.json().error.code, url).toBe("BAD_REQUEST");
    }
  });
});
