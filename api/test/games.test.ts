// The author's machine runs in Asia/Taipei. core.game.date is a timestamp
// without time zone holding CPBL local time; if node-postgres turned it into
// a JS Date in the process's zone, the JSON would come out 8 hours off. Pin
// the zone here so the test reproduces that setup on any machine (CI is UTC).
process.env.TZ = "Asia/Taipei";

import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type { FastifyInstance } from "fastify";
import type { Kysely } from "kysely";
import { buildApp } from "../src/app.js";
import { createDb, type Database } from "../src/db.js";
import { resetTestDb, TEST_DATABASE_URL, type TestDb } from "./helpers.js";

let testDb: TestDb;
let db: Kysely<Database>;
let app: FastifyInstance;
let assetId: string;

type GameRow = {
  season: number;
  kind: string;
  seq: number;
  date: string | null;
  stadium?: string;
  away?: [string, string, number[]];
  home?: [string, string, number[]];
};

async function insertGame(g: GameRow): Promise<string> {
  const { rows } = await testDb.pool.query<{ id: string }>(
    `INSERT INTO core.game (season, kind, seq, date, stadium, away_team_id, away_team, away_line,
       home_team_id, home_team, home_line, source_asset_id, source_published_at)
     VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, '2026-11-01T00:00:00Z')
     RETURNING id`,
    [
      g.season, g.kind, g.seq, g.date, g.stadium ?? null,
      g.away?.[0] ?? null, g.away?.[1] ?? null, g.away?.[2] ?? null,
      g.home?.[0] ?? null, g.home?.[1] ?? null, g.home?.[2] ?? null,
      assetId,
    ],
  );
  return rows[0]!.id;
}

async function insertPa(gameId: string, pa: Record<string, unknown>): Promise<string> {
  const row = { game_id: gameId, ...pa };
  const cols = Object.keys(row);
  const placeholders = cols.map((_, i) => "$" + (i + 1)).join(", ");
  const { rows } = await testDb.pool.query<{ id: string }>(
    "INSERT INTO core.plate_appearance (" + cols.join(", ") + ") VALUES (" + placeholders + ") RETURNING id",
    Object.values(row),
  );
  return rows[0]!.id;
}

// Detail of 2026-regular-1. Rows are inserted out of order on purpose, so the
// response order has to come from the query, not from insertion order.
//   away: batters AB1 (order 1), AB2 (order 2); pitcher AP1
//   home: batter HB1; pitcher HP1
//   PAs in game order: top 1 AB1 (3 pitches), top 1 AB2, bottom 1 HB1, top 2 AB1
async function insertDetail(gameId: string): Promise<void> {
  for (const [id, name] of [
    ["AB1", "Away Batter One"], ["AB2", "Away Batter Two"], ["AP1", "Away Pitcher"],
    ["HB1", "Home Batter"], ["HP1", "Home Pitcher"],
  ]) {
    await testDb.insertRow("core.player", { player_id: id, name });
  }
  await testDb.insertRow("core.batting_box", {
    game_id: gameId, side: "away", player_id: "AB2", order_no: 2, pa: 1, ab: 1, h: 1,
  });
  await testDb.insertRow("core.batting_box", {
    game_id: gameId, side: "away", player_id: "AB1", order_no: 1, pa: 2, ab: 2, so: 1,
  });
  await testDb.insertRow("core.batting_box", {
    game_id: gameId, side: "home", player_id: "HB1", order_no: 1, pa: 1, ab: 1, h: 1, hr: 1, r: 1, rbi: 1,
  });
  await testDb.insertRow("core.pitching_box", {
    game_id: gameId, side: "away", player_id: "AP1", order_no: 1, ip_outs: 0, bf: 1, h: 1, hr: 1, r: 1, er: 1,
  });
  await testDb.insertRow("core.pitching_box", {
    game_id: gameId, side: "home", player_id: "HP1", order_no: 1, ip_outs: 2, bf: 3, so: 1, np: 5,
  });

  const vsHome = { pitcher_id: "HP1", pitcher_name: "Home Pitcher" };
  const ab1 = { batter_id: "AB1", batter_name: "Away Batter One" };
  await insertPa(gameId, {
    side: "away", seq_in_game: 2, inning: 2, ...ab1, ...vsHome, result: "SO",
    outs: 0, bases: 0, away_score: 0, home_score: 1, end_outs: 1, end_bases: 0, end_away_score: 0, end_home_score: 1,
  });
  await insertPa(gameId, {
    side: "home", seq_in_game: 0, inning: 1, batter_id: "HB1", batter_name: "Home Batter",
    pitcher_id: "AP1", pitcher_name: "Away Pitcher", result: "HR", rbi: 1,
    outs: 0, bases: 0, away_score: 0, home_score: 0, end_outs: 0, end_bases: 0, end_away_score: 0, end_home_score: 1,
    wpa: "0.105", re24: "1.000",
  });
  await insertPa(gameId, {
    side: "away", seq_in_game: 1, inning: 1, batter_id: "AB2", batter_name: "Away Batter Two", ...vsHome,
    result: "1B", outs: 1, bases: 0, away_score: 0, home_score: 0, end_outs: 1, end_bases: 1, end_away_score: 0,
    end_home_score: 0,
  });
  const firstPa = await insertPa(gameId, {
    side: "away", seq_in_game: 0, inning: 1, ...ab1, ...vsHome, result: "GO", balls: 1, strikes: 1,
    outs: 0, bases: 0, away_score: 0, home_score: 0, end_outs: 1, end_bases: 0, end_away_score: 0, end_home_score: 0,
    re24: "-0.250", wpa: "-0.021",
  });
  // seq_in_pa follows the PA's events, so pitch numbers can have gaps (an
  // event that is not a pitch took seq 2).
  for (const [seq, code, type, velocity, x, y] of [
    [3, "H", "FF", "148.5", "10.00", "30.00"],
    [0, "B", "SL", null, "-60.00", "-10.00"],
    [1, "S", "FF", "147.0", null, null],
  ] as const) {
    await testDb.insertRow("core.pitch", {
      pa_id: firstPa, seq_in_pa: seq, pitch_code: code, pitch_type: type, velocity, coord_x: x, coord_y: y,
    });
  }
}

// Games (CPBL local time):
//   2026 regular 1  2026-03-28 18:35  AAA 3 - 1 BBB   (has the detail below)
//   2026 regular 2  2026-03-28 17:05  CCC 0 - 2 DDD   (earlier on the same day)
//   2026 regular 3  2026-03-27 23:30  late the day before
//   2026 regular 4  2026-03-29 00:10  just after midnight the day after
//   2026 challenge 1  2026-10-01 18:35
beforeAll(async () => {
  testDb = await resetTestDb();
  assetId = await testDb.insertAsset({
    releaseTag: "v0.1.1-2026",
    assetName: "CPBL-2026-OpenData.zip",
    publishedAt: "2026-11-01T00:00:00Z",
  });
  const game1 = await insertGame({
    season: 2026, kind: "regular", seq: 1, date: "2026-03-28 18:35:00", stadium: "Stadium A",
    away: ["AAA", "Team A", [0, 1, 0, 2, 0, 0, 0, 0, 0]],
    home: ["BBB", "Team B", [1, 0, 0, 0, 0, 0, 0, 0, 0]],
  });
  await insertGame({
    season: 2026, kind: "regular", seq: 2, date: "2026-03-28 17:05:00", stadium: "Stadium C",
    away: ["CCC", "Team C", [0, 0, 0, 0, 0, 0, 0, 0, 0]],
    home: ["DDD", "Team D", [0, 0, 2, 0, 0, 0, 0, 0]],
  });
  await insertGame({ season: 2026, kind: "regular", seq: 3, date: "2026-03-27 23:30:00" });
  await insertGame({ season: 2026, kind: "regular", seq: 4, date: "2026-03-29 00:10:00" });
  await insertGame({ season: 2026, kind: "challenge", seq: 1, date: "2026-10-01 18:35:00" });
  await insertDetail(game1);

  db = createDb(TEST_DATABASE_URL);
  app = buildApp({ db });
  await app.ready();
});

afterAll(async () => {
  await app?.close();
  await db?.destroy();
  await testDb?.close();
});

describe("games list", () => {
  it("games by date", async () => {
    const res = await app.inject({ method: "GET", url: "/games?date=2026-03-28" });
    expect(res.statusCode).toBe(200);
    const { data } = res.json();
    // Ordered by start time: seq 2 started first. Games late on the 27th or
    // just after midnight on the 29th are not on the 28th in local time.
    expect(data.map((g: { gameId: string }) => g.gameId)).toEqual(["2026-regular-2", "2026-regular-1"]);
    expect(data[1]).toEqual({
      gameId: "2026-regular-1",
      season: 2026,
      kind: "regular",
      seq: 1,
      // CPBL local time as stored, not shifted by the process's time zone.
      date: "2026-03-28T18:35:00",
      stadium: "Stadium A",
      away: { teamId: "AAA", name: "Team A", runs: 3 },
      home: { teamId: "BBB", name: "Team B", runs: 1 },
    });

    // A day with no games: empty list.
    const none = await app.inject({ method: "GET", url: "/games?date=2026-01-01" });
    expect(none.statusCode).toBe(200);
    expect(none.json().data).toEqual([]);
  });

  it("games requires date or season", async () => {
    for (const url of [
      "/games",
      "/games?kind=regular",
      "/games?date=2026-03-28&season=2026",
      // kind only narrows a season; with a date it would be silently ignored.
      "/games?date=2026-03-28&kind=regular",
      // Not a calendar date: rejected before it reaches PostgreSQL.
      "/games?date=2026-02-30",
      "/games?date=20260328",
      // Valid calendar dates outside the season range: year 0000 is one
      // PostgreSQL cannot bind as a date (would be a 500).
      "/games?date=0000-01-01",
      "/games?date=9999-12-31",
      "/games?date=1989-12-31",
      "/games?date=2101-01-01",
      "/games?season=2026&kind=spring",
    ]) {
      const res = await app.inject({ method: "GET", url });
      expect(res.statusCode, url).toBe(400);
      expect(res.json().error.code, url).toBe("BAD_REQUEST");
    }

    const unknown = await app.inject({ method: "GET", url: "/games?season=2019" });
    expect(unknown.statusCode).toBe(400);
    expect(unknown.json().error.code).toBe("UNKNOWN_SEASON");

    // A season defaults to regular games, ordered by date then seq.
    const season = await app.inject({ method: "GET", url: "/games?season=2026" });
    expect(season.statusCode).toBe(200);
    expect(season.json().data.map((g: { gameId: string }) => g.gameId)).toEqual([
      "2026-regular-3", "2026-regular-2", "2026-regular-1", "2026-regular-4",
    ]);
    const challenge = await app.inject({ method: "GET", url: "/games?season=2026&kind=challenge" });
    expect(challenge.json().data).toEqual([
      {
        gameId: "2026-challenge-1", season: 2026, kind: "challenge", seq: 1,
        date: "2026-10-01T18:35:00", stadium: null,
        away: { teamId: null, name: null, runs: null },
        home: { teamId: null, name: null, runs: null },
      },
    ]);
  });
});

describe("game detail", () => {
  it("game detail includes pitches with zone", async () => {
    const res = await app.inject({ method: "GET", url: "/games/2026-regular-1" });
    expect(res.statusCode).toBe(200);
    const { data } = res.json();

    expect(data).toMatchObject({
      gameId: "2026-regular-1", season: 2026, kind: "regular", seq: 1,
      date: "2026-03-28T18:35:00", stadium: "Stadium A",
      away: { teamId: "AAA", name: "Team A", runs: 3, lineScore: [0, 1, 0, 2, 0, 0, 0, 0, 0] },
      home: { teamId: "BBB", name: "Team B", runs: 1, lineScore: [1, 0, 0, 0, 0, 0, 0, 0, 0] },
    });

    // Box rows in batting order, with names from core.player.
    expect(data.away.batting.map((b: { playerId: string }) => b.playerId)).toEqual(["AB1", "AB2"]);
    expect(data.away.batting[0]).toMatchObject({ orderNo: 1, playerId: "AB1", name: "Away Batter One", pa: 2, so: 1 });
    expect(data.home.batting[0]).toMatchObject({ playerId: "HB1", name: "Home Batter", hr: 1, rbi: 1 });
    expect(data.away.pitching).toEqual([
      expect.objectContaining({ playerId: "AP1", name: "Away Pitcher", ipOuts: 0, bf: 1, er: 1 }),
    ]);
    expect(data.home.pitching[0]).toMatchObject({ playerId: "HP1", name: "Home Pitcher", ipOuts: 2, np: 5 });

    // Game order: inning, then the top (away) half before the bottom (home).
    const order = data.plateAppearances.map(
      (pa: { inning: number; side: string; batter: { id: string } }) => [pa.inning, pa.side, pa.batter.id].join("-"),
    );
    expect(order).toEqual(["1-away-AB1", "1-away-AB2", "1-home-HB1", "2-away-AB1"]);

    const first = data.plateAppearances[0];
    expect(first).toMatchObject({
      inning: 1, side: "away",
      batter: { id: "AB1", name: "Away Batter One" },
      pitcher: { id: "HP1", name: "Home Pitcher" },
      outs: 0, bases: 0, balls: 1, strikes: 1, awayScore: 0, homeScore: 0,
      endOuts: 1, endBases: 0, endAwayScore: 0, endHomeScore: 0,
      result: "GO", re24: -0.25, wpa: -0.021,
    });
    // Pitches in order; numeric columns come back as numbers, and zone is the
    // pitcher's-view zone of the location (null without one).
    expect(first.pitches).toEqual([
      { seqInPa: 0, pitchCode: "B", pitchType: "SL", velocity: null, x: -60, y: -10, zone: 13 },
      { seqInPa: 1, pitchCode: "S", pitchType: "FF", velocity: 147, x: null, y: null, zone: null },
      { seqInPa: 3, pitchCode: "H", pitchType: "FF", velocity: 148.5, x: 10, y: 30, zone: 2 },
    ]);
    expect(data.plateAppearances[2]).toMatchObject({ result: "HR", rbi: 1, endHomeScore: 1, wpa: 0.105, re24: 1 });
    expect(data.plateAppearances[1].pitches).toEqual([]);
  });
});

describe("game id", () => {
  it("malformed gameId returns 400", async () => {
    for (const id of [
      "2026-regular",
      "2026-spring-1",
      "26-regular-1",
      "2026-regular-12345",
      "2026-regular-1x",
      "2026-regular--1",
      "2026-Regular-1",
      "1%3B%20DROP%20TABLE%20core.game",
    ]) {
      const res = await app.inject({ method: "GET", url: "/games/" + id });
      expect(res.statusCode, id).toBe(400);
      expect(res.json().error.code, id).toBe("BAD_REQUEST");
    }

    // Well-formed but not loaded: 404.
    for (const id of ["2026-regular-99", "2026-taiwan_series-1", "2019-regular-1"]) {
      const res = await app.inject({ method: "GET", url: "/games/" + id });
      expect(res.statusCode, id).toBe(404);
      expect(res.json(), id).toEqual({ error: { code: "NOT_FOUND", message: "Game " + id + " not found" } });
    }
  });
});
