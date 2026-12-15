import type { Kysely } from "kysely";
import type { Database } from "../db.js";
import { qualifiedThresholds } from "../lookups.js";
import type { Kind } from "../params.js";
import type { StatsRepository } from "../services/percentileService.js";

const battingColumns = [
  "pa", "woba", "obp", "slg", "iso", "babip",
  "k_pct as kPct", "bb_pct as bbPct",
] as const;

const pitchingColumns = [
  "ip_outs as ipOuts", "fip", "era", "whip",
  "k_pct as kPct", "bb_pct as bbPct",
] as const;

/** Kysely implementation of the storage port the percentile service needs. */
export function statsRepository(db: Kysely<Database>): StatsRepository {
  return {
    async playerName(playerId) {
      const row = await db
        .selectFrom("core.player")
        .select("name")
        .where("player_id", "=", playerId)
        .executeTakeFirst();
      return row?.name ?? null;
    },

    async seasonExists(season) {
      const row = await db
        .selectFrom("core.game")
        .select("season")
        .where("season", "=", season)
        .limit(1)
        .executeTakeFirst();
      return row !== undefined;
    },

    thresholds: (season, kind: Kind) => qualifiedThresholds(db, season, kind),

    async battingLine(playerId, season, kind) {
      const row = await db
        .selectFrom("stats.batting_season")
        .select(battingColumns)
        .where("player_id", "=", playerId)
        .where("season", "=", season)
        .where("kind", "=", kind)
        .executeTakeFirst();
      return row ?? null;
    },

    async pitchingLine(playerId, season, kind) {
      const row = await db
        .selectFrom("stats.pitching_season")
        .select(pitchingColumns)
        .where("player_id", "=", playerId)
        .where("season", "=", season)
        .where("kind", "=", kind)
        .executeTakeFirst();
      return row ?? null;
    },

    battingPool: (season, kind, minPa) =>
      db
        .selectFrom("stats.batting_season")
        .select(battingColumns)
        .where("season", "=", season)
        .where("kind", "=", kind)
        .where("pa", ">=", minPa)
        .execute(),

    pitchingPool: (season, kind, minOuts) =>
      db
        .selectFrom("stats.pitching_season")
        .select(pitchingColumns)
        .where("season", "=", season)
        .where("kind", "=", kind)
        .where("ip_outs", ">=", minOuts)
        .execute(),
  };
}
