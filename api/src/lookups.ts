// Small queries several routes run before their main query.

import type { Kysely } from "kysely";
import type { Database } from "./db.js";
import type { Kind } from "./params.js";
import { httpError } from "./responses.js";

// Throws 400 UNKNOWN_SEASON unless core.game has at least one game of this
// season (any kind). A season with games but no rows for the requested kind
// is not an error: it answers with an empty list, like any empty filter.
export async function assertSeasonExists(db: Kysely<Database>, season: number): Promise<void> {
  const row = await db
    .selectFrom("core.game")
    .select("season")
    .where("season", "=", season)
    .limit(1)
    .executeTakeFirst();
  if (!row) {
    throw httpError(400, "UNKNOWN_SEASON", `Season ${season} has no loaded games`);
  }
}

export type Thresholds = { minPA: number; minIP: number };

// The qualified thresholds of a season and kind (stats.qualified), or 0 / 0
// when that season and kind has no row, so every player is listed.
export async function qualifiedThresholds(
  db: Kysely<Database>,
  season: number,
  kind: Kind,
): Promise<Thresholds> {
  const row = await db
    .selectFrom("stats.qualified")
    .select(["min_pa", "min_ip"])
    .where("season", "=", season)
    .where("kind", "=", kind)
    .executeTakeFirst();
  return { minPA: row?.min_pa ?? 0, minIP: row?.min_ip ?? 0 };
}
