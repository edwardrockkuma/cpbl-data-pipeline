import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type { FastifyInstance } from "fastify";
import type { Kysely } from "kysely";
import { buildApp } from "../src/app.js";
import { createDb, type Database } from "../src/db.js";
import { resetTestDb, TEST_DATABASE_URL, type TestDb } from "./helpers.js";

let testDb: TestDb;
let db: Kysely<Database>;
let app: FastifyInstance;

const NOTE = "Rebas 資料為人工記錄，進壘點仰賴轉播畫面判讀";

// Issues (created_at UTC):
//   2026 regular  20 x warning result_unknown     2026-11-01 00:00 + i minutes, seq = i + 1
//   2026 regular   2 x error   pa_box_mismatch    2026-11-02 00:00 (same instant; id breaks the tie)
//   2026 regular   1 x warning pa_box_mismatch    2026-10-01 00:00
//   2025 regular   1 x warning result_unknown     2026-12-01 00:00
//   2024           1 x error   game_rejected      2026-12-01 12:00 (every 2024 game rejected:
//                                                 no row in core.game)
//   no game        1 x error   invalid_json       2026-12-02 00:00 (asset-level, NULL season)
// core.game has 2026 and 2025 games only.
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

  const issue = (row: Record<string, unknown>) =>
    testDb.insertRow("raw.data_quality_issue", { asset_id: asset, detail: {}, ...row });
  for (let i = 0; i < 20; i++) {
    await issue({
      season: 2026, kind: "regular", seq: i + 1, severity: "warning", issue_type: "result_unknown",
      detail: { path: "awayPAList[" + i + "]", value: "SH_X" },
      created_at: new Date(Date.UTC(2026, 10, 1, 0, i)).toISOString(),
    });
  }
  for (const seq of [7, 8]) {
    await issue({
      season: 2026, kind: "regular", seq, severity: "error", issue_type: "pa_box_mismatch",
      created_at: "2026-11-02T00:00:00Z",
    });
  }
  await issue({
    season: 2026, kind: "regular", seq: 9, severity: "warning", issue_type: "pa_box_mismatch",
    created_at: "2026-10-01T00:00:00Z",
  });
  await issue({
    season: 2025, kind: "regular", seq: 3, severity: "warning", issue_type: "result_unknown",
    created_at: "2026-12-01T00:00:00Z",
  });
  await issue({
    season: 2024, kind: "regular", seq: 5, severity: "error", issue_type: "game_rejected",
    created_at: "2026-12-01T12:00:00Z",
  });
  await issue({
    season: null, kind: null, seq: null, severity: "error", issue_type: "invalid_json",
    detail: { member: "CPBL-2026-G999.json" }, created_at: "2026-12-02T00:00:00Z",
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

describe("data quality", () => {
  it("data quality groups by issue type", async () => {
    const res = await app.inject({ method: "GET", url: "/data-quality?season=2026" });
    expect(res.statusCode).toBe(200);
    const { data } = res.json();
    expect(data.season).toBe(2026);
    expect(data.note).toBe(NOTE);
    // Grouped by issue type and severity, largest group first.
    expect(data.groups).toEqual([
      { issueType: "result_unknown", severity: "warning", count: 20 },
      { issueType: "pa_box_mismatch", severity: "error", count: 2 },
      { issueType: "pa_box_mismatch", severity: "warning", count: 1 },
    ]);

    // The 20 most recent: newest first, ties broken by the newer id.
    expect(data.recent).toHaveLength(20);
    expect(data.recent.slice(0, 3).map((r: { seq: number }) => r.seq)).toEqual([8, 7, 20]);
    expect(data.recent[0]).toEqual({
      gameId: "2026-regular-8", season: 2026, kind: "regular", seq: 8,
      severity: "error", issueType: "pa_box_mismatch", detail: {},
      createdAt: "2026-11-02T00:00:00.000Z",
    });
    expect(data.recent[2]).toMatchObject({
      issueType: "result_unknown", detail: { path: "awayPAList[19]", value: "SH_X" },
    });
    // The oldest 2026 issues fall outside the 20.
    expect(data.recent.at(-1)).toMatchObject({ issueType: "result_unknown", seq: 3 });

    // Without a season every issue counts, including asset-level ones that
    // belong to no game.
    const all = (await app.inject({ method: "GET", url: "/data-quality" })).json().data;
    expect(all.season).toBeNull();
    expect(all.note).toBe(NOTE);
    expect(all.groups).toEqual([
      { issueType: "result_unknown", severity: "warning", count: 21 },
      { issueType: "pa_box_mismatch", severity: "error", count: 2 },
      { issueType: "game_rejected", severity: "error", count: 1 },
      { issueType: "invalid_json", severity: "error", count: 1 },
      { issueType: "pa_box_mismatch", severity: "warning", count: 1 },
    ]);
    expect(all.recent[0]).toEqual({
      gameId: null, season: null, kind: null, seq: null,
      severity: "error", issueType: "invalid_json", detail: { member: "CPBL-2026-G999.json" },
      createdAt: "2026-12-02T00:00:00.000Z",
    });

    // A season whose games were all rejected has issues but no games; its
    // issues are still reachable.
    const rejected = await app.inject({ method: "GET", url: "/data-quality?season=2024" });
    expect(rejected.statusCode).toBe(200);
    expect(rejected.json().data.groups).toEqual([{ issueType: "game_rejected", severity: "error", count: 1 }]);

    const unknown = await app.inject({ method: "GET", url: "/data-quality?season=2019" });
    expect(unknown.statusCode).toBe(400);
    expect(unknown.json().error.code).toBe("UNKNOWN_SEASON");
    const bad = await app.inject({ method: "GET", url: "/data-quality?season=abc" });
    expect(bad.statusCode).toBe(400);
    expect(bad.json().error.code).toBe("BAD_REQUEST");
  });
});
