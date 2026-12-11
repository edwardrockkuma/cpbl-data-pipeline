// Test database helpers.
//
// Tests run against TEST_DATABASE_URL (the cpbl_test database of the compose
// postgres). The Python suite (make test-py) uses the same database and also
// rebuilds the schema, so do not run the two suites at the same time. Within
// this suite vitest runs files one after another (fileParallelism: false in
// vitest.config.ts) for the same reason.
//
// Inserts go through a plain pg pool, not Kysely: the API's Database type
// marks every column read-only, so Kysely cannot write test rows.

import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import pg from "pg";

export const TEST_DATABASE_URL =
  process.env.TEST_DATABASE_URL ?? "postgresql://cpbl:cpbl@localhost:5434/cpbl_test";

// Shared with the Python pipeline: one set of SQL files defines the schema.
const MIGRATIONS_DIR = fileURLToPath(new URL("../../db/migrations/", import.meta.url));

export type TestDb = {
  pool: pg.Pool;
  insertAsset(asset: { releaseTag: string; assetName: string; publishedAt: string }): Promise<string>;
  insertGame(game: {
    season: number;
    kind: string;
    seq: number;
    sourceAssetId: string;
    sourcePublishedAt: string;
  }): Promise<string>;
  // Inserts one row into any table. Columns not given fall back to the
  // table's defaults, so callers spread BATTING_ZEROS / PITCHING_ZEROS for
  // the NOT NULL counts they are not testing.
  insertRow(table: string, row: Record<string, unknown>): Promise<void>;
  close(): Promise<void>;
};

// Every NOT NULL count of stats.batting_season / stats.pitching_season set to
// 0, so a test only spells out the columns it is about.
export const BATTING_ZEROS = Object.fromEntries(
  ["g", "pa", "ab", "r", "h", "singles", "doubles", "triples", "hr", "tb", "rbi", "bb", "ibb",
    "hbp", "so", "sh", "sf", "gidp", "sb", "cs"].map((c) => [c, 0]),
);
export const PITCHING_ZEROS = Object.fromEntries(
  ["g", "ip_outs", "bf", "np", "h", "hr", "bb", "ibb", "hb", "so", "r", "er", "ip"].map((c) => [c, 0]),
);

// Drops raw / core / stats and applies every migration in filename order,
// giving each test file an empty schema identical to production.
export async function resetTestDb(): Promise<TestDb> {
  const pool = new pg.Pool({ connectionString: TEST_DATABASE_URL, max: 2 });
  await pool.query("DROP SCHEMA IF EXISTS stats, core, raw CASCADE");
  const files = (await readdir(MIGRATIONS_DIR)).filter((f) => f.endsWith(".sql")).sort();
  for (const file of files) {
    // No parameters, so pg uses the simple query protocol, which accepts a
    // file of several statements in one call.
    await pool.query(await readFile(path.join(MIGRATIONS_DIR, file), "utf8"));
  }

  return {
    pool,
    async insertAsset({ releaseTag, assetName, publishedAt }) {
      const { rows } = await pool.query<{ id: string }>(
        `INSERT INTO raw.ingested_asset
           (release_tag, asset_name, published_at, sha256, game_count, rejected_count, issue_count)
         VALUES ($1, $2, $3, 'test', 0, 0, 0)
         RETURNING id`,
        [releaseTag, assetName, publishedAt],
      );
      return rows[0]!.id;
    },
    async insertGame({ season, kind, seq, sourceAssetId, sourcePublishedAt }) {
      const { rows } = await pool.query<{ id: string }>(
        `INSERT INTO core.game (season, kind, seq, source_asset_id, source_published_at)
         VALUES ($1, $2, $3, $4, $5)
         RETURNING id`,
        [season, kind, seq, sourceAssetId, sourcePublishedAt],
      );
      return rows[0]!.id;
    },
    async insertRow(table, row) {
      // Table and column names come from test code only, never from input.
      const cols = Object.keys(row);
      const placeholders = cols.map((_, i) => `$${i + 1}`).join(", ");
      await pool.query(
        `INSERT INTO ${table} (${cols.join(", ")}) VALUES (${placeholders})`,
        Object.values(row),
      );
    },
    close: () => pool.end(),
  };
}
