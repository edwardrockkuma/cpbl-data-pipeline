import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type { FastifyInstance } from "fastify";
import type { Kysely } from "kysely";
import { buildApp } from "../src/app.js";
import { createDb, type Database } from "../src/db.js";
import { resetTestDb, TEST_DATABASE_URL, type TestDb } from "./helpers.js";

const ATTRIBUTION =
  "Data: Rebas Open Data (https://github.com/rebas-tw/rebas.tw-open-data), ODC-By 1.0";

let testDb: TestDb;
let db: Kysely<Database>;
let app: FastifyInstance;

beforeAll(async () => {
  testDb = await resetTestDb();
  const old2025 = await testDb.insertAsset({
    releaseTag: "v0.1.0-2025",
    assetName: "CPBL-2025-OpenData.zip",
    publishedAt: "2025-12-01T00:00:00Z",
  });
  const old2026 = await testDb.insertAsset({
    releaseTag: "v0.1.0-2026",
    assetName: "CPBL-2026-OpenData.zip",
    publishedAt: "2026-06-01T00:00:00Z",
  });
  const new2026 = await testDb.insertAsset({
    releaseTag: "v0.1.1-2026",
    assetName: "CPBL-2026-OpenData.zip",
    publishedAt: "2026-11-01T00:00:00Z",
  });
  const challenge2026 = await testDb.insertAsset({
    releaseTag: "v0.1.1-2026",
    assetName: "CPBL-2026-Challenge-OpenData.zip",
    publishedAt: "2026-11-01T00:00:00Z",
  });
  // 2026 regular: one game still from the older release, two from the newer.
  for (const [seq, asset, at] of [
    [1, old2026, "2026-06-01T00:00:00Z"],
    [2, new2026, "2026-11-01T00:00:00Z"],
    [3, new2026, "2026-11-01T00:00:00Z"],
  ] as const) {
    await testDb.insertGame({ season: 2026, kind: "regular", seq, sourceAssetId: asset, sourcePublishedAt: at });
  }
  await testDb.insertGame({
    season: 2026, kind: "challenge", seq: 1, sourceAssetId: challenge2026, sourcePublishedAt: "2026-11-01T00:00:00Z",
  });
  await testDb.insertGame({
    season: 2025, kind: "regular", seq: 1, sourceAssetId: old2025, sourcePublishedAt: "2025-12-01T00:00:00Z",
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

describe("GET /seasons", () => {
  it("GET /seasons returns seasons with attribution", async () => {
    const res = await app.inject({ method: "GET", url: "/seasons" });
    expect(res.statusCode).toBe(200);
    expect(res.json()).toEqual({
      data: [
        { season: 2026, kind: "challenge", games: 1, sourceRelease: "v0.1.1-2026" },
        { season: 2026, kind: "regular", games: 3, sourceRelease: "v0.1.1-2026" },
        { season: 2025, kind: "regular", games: 1, sourceRelease: "v0.1.0-2025" },
      ],
      attribution: ATTRIBUTION,
    });
  });
});
