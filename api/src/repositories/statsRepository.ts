import type { Kysely } from "kysely";
import type { Database } from "../db.js";
import { playerName, qualifiedThresholds, seasonHasGames } from "../lookups.js";
import type { StatsRepository } from "../services/percentileService.js";
import { battingSelect, pitchingSelect } from "../stat-columns.js";

/** Kysely implementation of the storage port the percentile service needs. */
export function statsRepository(db: Kysely<Database>): StatsRepository {
  return {
    playerName: (playerId) => playerName(db, playerId),
    seasonExists: (season) => seasonHasGames(db, season),
    thresholds: (season, kind) => qualifiedThresholds(db, season, kind),

    async battingLine(playerId, season, kind) {
      const row = await db
        .selectFrom("stats.batting_season as b")
        .select(battingSelect)
        .where("b.player_id", "=", playerId)
        .where("b.season", "=", season)
        .where("b.kind", "=", kind)
        .executeTakeFirst();
      return row ?? null;
    },

    async pitchingLine(playerId, season, kind) {
      const row = await db
        .selectFrom("stats.pitching_season as p")
        .select(pitchingSelect)
        .where("p.player_id", "=", playerId)
        .where("p.season", "=", season)
        .where("p.kind", "=", kind)
        .executeTakeFirst();
      return row ?? null;
    },

    battingPool: (season, kind, minPa) =>
      db
        .selectFrom("stats.batting_season as b")
        .select(battingSelect)
        .where("b.season", "=", season)
        .where("b.kind", "=", kind)
        .where("b.pa", ">=", minPa)
        .execute(),

    pitchingPool: (season, kind, minOuts) =>
      db
        .selectFrom("stats.pitching_season as p")
        .select(pitchingSelect)
        .where("p.season", "=", season)
        .where("p.kind", "=", kind)
        .where("p.ip_outs", ">=", minOuts)
        .execute(),
  };
}
