import type { FastifyPluginAsync } from "fastify";
import { sql, type Kysely } from "kysely";
import type { Database } from "../db.js";
import { envelope, errorResponses, ok, type Envelope } from "../responses.js";

export type SeasonSummary = {
  season: number;
  kind: string;
  games: number;
  // release_tag of the newest published asset among this season / kind's
  // games; null only if none of its games has a source asset.
  sourceRelease: string | null;
};

const seasonSummarySchema = {
  type: "object",
  required: ["season", "kind", "games", "sourceRelease"],
  additionalProperties: false,
  properties: {
    season: { type: "integer", examples: [2026] },
    kind: { type: "string", enum: ["regular", "challenge", "taiwan_series"] },
    games: { type: "integer", minimum: 0 },
    sourceRelease: { type: ["string", "null"], examples: ["v0.1.1-2026"] },
  },
} as const;

export async function listSeasons(db: Kysely<Database>): Promise<SeasonSummary[]> {
  return db
    .selectFrom("core.game as g")
    .leftJoin("raw.ingested_asset as a", "a.id", "g.source_asset_id")
    .select([
      "g.season",
      "g.kind",
      // count(*) is bigint, which node-postgres returns as a string.
      sql<number>`count(*)::int`.as("games"),
      // Newest asset wins, mirroring how the loader decides which release a
      // game comes from. a.id breaks ties between assets published together.
      sql<string | null>`(array_agg(a.release_tag ORDER BY a.published_at DESC, a.id DESC)
        FILTER (WHERE a.id IS NOT NULL))[1]`.as("sourceRelease"),
    ])
    .groupBy(["g.season", "g.kind"])
    .orderBy("g.season", "desc")
    .orderBy("g.kind")
    .execute();
}

export const seasonsRoutes: FastifyPluginAsync<{ db: Kysely<Database> }> = async (app, { db }) => {
  app.get<{ Reply: Envelope<SeasonSummary[]> }>(
    "/seasons",
    {
      schema: {
        summary: "Seasons and game kinds with loaded data",
        description:
          "One row per season and kind (regular, challenge, taiwan_series), " +
          "newest season first, with the number of games and the source release.",
        tags: ["seasons"],
        querystring: { type: "object", additionalProperties: false, properties: {} },
        response: { 200: envelope({ type: "array", items: seasonSummarySchema }), ...errorResponses },
      },
    },
    async () => ok(await listSeasons(db)),
  );
};
