import type { FastifyPluginAsync } from "fastify";
import type { Kysely } from "kysely";
import type { Database } from "../db.js";
import { assertSeasonExists } from "../lookups.js";
import { kindParam, seasonParam, type Kind } from "../params.js";
import { envelope, errorResponses, httpError, ok } from "../responses.js";
import {
  battingSelect,
  battingStatsProperties,
  objectSchema,
  pitchingSelect,
  pitchingStatsProperties,
} from "../stat-columns.js";

type Db = Kysely<Database>;
type Params = { playerId: string };

const paramsSchema = {
  type: "object",
  required: ["playerId"],
  additionalProperties: false,
  properties: {
    // Upstream ids are short alphanumeric codes; the pattern keeps anything
    // else (spaces, quotes, very long strings) out of the query entirely.
    playerId: { type: "string", pattern: "^[A-Za-z0-9_-]{1,32}$", examples: ["0000005094"] },
  },
} as const;

// Returns the player's current name, or throws 404 NOT_FOUND.
async function requirePlayer(db: Db, playerId: string): Promise<string> {
  const row = await db
    .selectFrom("core.player")
    .select("name")
    .where("player_id", "=", playerId)
    .executeTakeFirst();
  if (!row) throw httpError(404, "NOT_FOUND", `Player ${playerId} not found`);
  return row.name;
}

// The newest season in which the player has a batting or pitching line of
// this kind, or null if they have none.
async function latestSeason(db: Db, playerId: string, kind: Kind): Promise<number | null> {
  const [batting, pitching] = await Promise.all(
    (["stats.batting_season", "stats.pitching_season"] as const).map((table) =>
      db
        .selectFrom(table)
        .select((eb) => eb.fn.max("season").as("season"))
        .where("player_id", "=", playerId)
        .where("kind", "=", kind)
        .executeTakeFirst(),
    ),
  );
  const seasons = [batting?.season, pitching?.season].filter((s): s is number => s != null);
  return seasons.length > 0 ? Math.max(...seasons) : null;
}

const playerSchema = objectSchema({
  playerId: { type: "string" },
  name: { type: "string", description: "Current name" },
  names: {
    type: "array",
    description: "Every name the player has appeared under, oldest first",
    items: objectSchema({
      name: { type: "string" },
      firstSeenSeason: {
        type: ["integer", "null"],
        description: "Season of the first game under this name; null if unknown",
      },
    }),
  },
  season: {
    type: ["integer", "null"],
    description:
      "Season of the stats below: the requested one, or the player's latest season with stats " +
      "of this kind; null if they have none",
  },
  kind: { type: "string", enum: ["regular", "challenge", "taiwan_series"] },
  batting: {
    anyOf: [
      objectSchema(battingStatsProperties),
      { type: "null" },
    ],
    description: "Batting line; bbPct excludes intentional walks. null without plate appearances.",
  },
  pitching: {
    anyOf: [
      objectSchema(pitchingStatsProperties),
      { type: "null" },
    ],
    description: "Pitching line; bbPct includes intentional walks. null without innings.",
  },
});

const arsenalRowSchema = objectSchema({
  pitchType: { type: "string", description: "Upstream pitch type code, as is (FF, SL, CH, SW, ...)" },
  pitches: { type: "integer", minimum: 0 },
  usagePct: {
    type: "number",
    description: "Share of the pitcher's typed pitches; a pitcher's values sum to 1",
  },
  avgVelo: { type: ["number", "null"], description: "km/h, pitches without a reading ignored" },
  maxVelo: { type: ["number", "null"], description: "km/h" },
  swings: { type: "integer", minimum: 0 },
  whiffs: { type: "integer", minimum: 0 },
  whiffPct: { type: ["number", "null"], description: "whiffs / swings; null without swings" },
});

const zoneRowSchema = objectSchema({
  zone: {
    type: "integer",
    description: "Pitcher's view: 1-9 inside the strike zone (3x3), 11-14 the four outside corners",
  },
  pitches: { type: "integer", minimum: 0 },
  swings: { type: "integer", minimum: 0 },
  whiffs: { type: "integer", minimum: 0 },
});

export const playersRoutes: FastifyPluginAsync<{ db: Db }> = async (app, { db }) => {
  app.get<{ Params: Params; Querystring: { season?: number; kind: Kind } }>(
    "/players/:playerId",
    {
      schema: {
        summary: "Player profile and season stats",
        description:
          "Current name, name history, and the batting and pitching lines of one season and kind. " +
          "Without season, the player's latest season with stats of that kind is used.",
        tags: ["players"],
        params: paramsSchema,
        querystring: {
          type: "object",
          additionalProperties: false,
          properties: { season: seasonParam, kind: kindParam },
        },
        response: { 200: envelope(playerSchema), ...errorResponses },
      },
    },
    async (request) => {
      const { playerId } = request.params;
      const { kind } = request.query;
      const name = await requirePlayer(db, playerId);
      let season: number | null;
      if (request.query.season !== undefined) {
        season = request.query.season;
        await assertSeasonExists(db, season);
      } else {
        season = await latestSeason(db, playerId, kind);
      }

      const names = await db
        .selectFrom("core.player_name as n")
        .leftJoin("core.game as g", "g.id", "n.first_seen_game_id")
        .select(["n.name", "g.season as firstSeenSeason"])
        .where("n.player_id", "=", playerId)
        // Oldest first; core.game.id follows load order, not play order, so
        // it is not used. Names of unknown age go last.
        .orderBy("g.season", (ob) => ob.asc().nullsLast())
        .orderBy("g.date", (ob) => ob.asc().nullsLast())
        .orderBy("n.name")
        .execute();

      const [batting, pitching] =
        season === null
          ? [undefined, undefined]
          : await Promise.all([
              db
                .selectFrom("stats.batting_season as b")
                .select(battingSelect)
                .where("b.player_id", "=", playerId)
                .where("b.season", "=", season)
                .where("b.kind", "=", kind)
                .executeTakeFirst(),
              db
                .selectFrom("stats.pitching_season as p")
                .select(pitchingSelect)
                .where("p.player_id", "=", playerId)
                .where("p.season", "=", season)
                .where("p.kind", "=", kind)
                .executeTakeFirst(),
            ]);

      return ok({
        playerId,
        name,
        names,
        season,
        kind,
        batting: batting ?? null,
        pitching: pitching ?? null,
      });
    },
  );

  app.get<{ Params: Params; Querystring: { season: number; kind: Kind } }>(
    "/players/:playerId/arsenal",
    {
      schema: {
        summary: "Pitch arsenal",
        description:
          "The pitcher's pitch mix in one season and kind, most used first. " +
          "An existing player with no typed pitches gets an empty list.",
        tags: ["players"],
        params: paramsSchema,
        querystring: {
          type: "object",
          additionalProperties: false,
          required: ["season"],
          properties: { season: seasonParam, kind: kindParam },
        },
        response: { 200: envelope({ type: "array", items: arsenalRowSchema }), ...errorResponses },
      },
    },
    async (request) => {
      const { playerId } = request.params;
      const { season, kind } = request.query;
      await requirePlayer(db, playerId);
      await assertSeasonExists(db, season);
      const rows = await db
        .selectFrom("stats.pitch_arsenal")
        .select([
          "pitch_type as pitchType",
          "pitches",
          "usage_pct as usagePct",
          "avg_velo as avgVelo",
          "max_velo as maxVelo",
          "swings",
          "whiffs",
          "whiff_pct as whiffPct",
        ])
        .where("player_id", "=", playerId)
        .where("season", "=", season)
        .where("kind", "=", kind)
        .orderBy("pitches", "desc")
        .orderBy("pitch_type")
        .execute();
      return ok(rows);
    },
  );

  app.get<{ Params: Params; Querystring: { season: number; kind: Kind; role: "pitcher" | "batter" } }>(
    "/players/:playerId/zones",
    {
      schema: {
        summary: "Pitch location by zone",
        description:
          "Pitches, swings and whiffs per zone for one season and kind, as a pitcher (pitches " +
          "thrown) or as a batter (pitches seen). At most 13 rows, zones without pitches omitted.",
        tags: ["players"],
        params: paramsSchema,
        querystring: {
          type: "object",
          additionalProperties: false,
          required: ["season", "role"],
          properties: {
            season: seasonParam,
            kind: kindParam,
            role: { type: "string", enum: ["pitcher", "batter"] },
          },
        },
        response: {
          200: envelope({ type: "array", maxItems: 13, items: zoneRowSchema }),
          ...errorResponses,
        },
      },
    },
    async (request) => {
      const { playerId } = request.params;
      const { season, kind, role } = request.query;
      await requirePlayer(db, playerId);
      await assertSeasonExists(db, season);
      const rows = await db
        .selectFrom("stats.zone_split")
        .select(["zone", "pitches", "swings", "whiffs"])
        .where("player_id", "=", playerId)
        .where("season", "=", season)
        .where("kind", "=", kind)
        .where("role", "=", role)
        .orderBy("zone")
        .execute();
      return ok(rows);
    },
  );
};
