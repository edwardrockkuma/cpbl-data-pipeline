import type { FastifyPluginAsync } from "fastify";
import { sql, type Kysely } from "kysely";
import type { Database } from "../db.js";
import { seasonParam } from "../params.js";
import { envelope, errorResponses, httpError, ok } from "../responses.js";
import { objectSchema } from "../stat-columns.js";

type Db = Kysely<Database>;

// Shown with every answer: the issues below are mostly the upstream data's
// nature, not loader bugs (D4: record and continue).
export const DATA_QUALITY_NOTE = "Rebas 資料為人工記錄，進壘點仰賴轉播畫面判讀";

const RECENT_LIMIT = 20;

const issueGroupSchema = objectSchema({
  issueType: { type: "string" },
  severity: { type: "string", enum: ["error", "warning"] },
  count: { type: "integer", minimum: 1 },
});

const issueSchema = objectSchema({
  gameId: {
    type: ["string", "null"],
    description: "The game the issue belongs to (see /games/{gameId}); null for asset-level issues",
  },
  season: { type: ["integer", "null"] },
  kind: { type: ["string", "null"] },
  seq: { type: ["integer", "null"] },
  severity: {
    type: "string",
    enum: ["error", "warning"],
    description: "error: the game was rejected (structural problem); warning: loaded as is",
  },
  issueType: { type: "string" },
  detail: {
    type: "object",
    additionalProperties: true,
    description: "Issue-specific fields (path, value, expected, actual, ...)",
  },
  createdAt: { type: "string", format: "date-time" },
});

const dataQualitySchema = objectSchema({
  season: { type: ["integer", "null"], description: "The requested season; null for all issues" },
  note: { type: "string", const: DATA_QUALITY_NOTE },
  groups: {
    type: "array",
    description: "Issue counts per issue type and severity, largest first",
    items: issueGroupSchema,
  },
  recent: {
    type: "array",
    maxItems: RECENT_LIMIT,
    description: `The ${RECENT_LIMIT} most recently recorded issues, newest first`,
    items: issueSchema,
  },
});

// A season is known if it has games or issues. Unlike assertSeasonExists
// (core.game only), a season whose every game was rejected still has its
// issues to show, and those are exactly what this endpoint is for.
async function assertSeasonKnown(db: Db, season: number): Promise<void> {
  const [game, issue] = await Promise.all([
    db.selectFrom("core.game").select("season").where("season", "=", season).limit(1).executeTakeFirst(),
    db
      .selectFrom("raw.data_quality_issue")
      .select("season")
      .where("season", "=", season)
      .limit(1)
      .executeTakeFirst(),
  ]);
  if (!game && !issue) {
    throw httpError(400, "UNKNOWN_SEASON", `Season ${season} has no loaded games or issues`);
  }
}

export const dataQualityRoutes: FastifyPluginAsync<{ db: Db }> = async (app, { db }) => {
  app.get<{ Querystring: { season?: number } }>(
    "/data-quality",
    {
      schema: {
        summary: "Data quality issues recorded while loading",
        description:
          "Inconsistencies are recorded and the game is still loaded; only structural errors " +
          "reject a game. Counts per issue type and severity plus the most recent issues. " +
          "Without season, every issue is included, asset-level ones (no season) too.",
        tags: ["data-quality"],
        querystring: {
          type: "object",
          additionalProperties: false,
          properties: {
            season: {
              ...seasonParam,
              description: "Season year; must have games or issues, otherwise 400 UNKNOWN_SEASON",
            },
          },
        },
        response: { 200: envelope(dataQualitySchema), ...errorResponses },
      },
    },
    async (request) => {
      const { season } = request.query;
      if (season !== undefined) await assertSeasonKnown(db, season);

      let base = db.selectFrom("raw.data_quality_issue as i");
      if (season !== undefined) base = base.where("i.season", "=", season);

      const [groups, recent] = await Promise.all([
        base
          .select([
            "i.issue_type as issueType",
            "i.severity",
            // count(*) is bigint, which node-postgres returns as a string.
            sql<number>`count(*)::int`.as("count"),
          ])
          .groupBy(["i.issue_type", "i.severity"])
          .orderBy("count", "desc")
          .orderBy("i.issue_type")
          .orderBy("i.severity")
          .execute(),
        base
          .select([
            "i.season", "i.kind", "i.seq", "i.severity", "i.issue_type as issueType", "i.detail",
            "i.created_at",
          ])
          // Issues of one game are inserted together and share created_at;
          // id breaks the tie so the order is stable.
          .orderBy("i.created_at", "desc")
          .orderBy("i.id", "desc")
          .limit(RECENT_LIMIT)
          .execute(),
      ]);

      return ok({
        season: season ?? null,
        note: DATA_QUALITY_NOTE,
        groups,
        recent: recent.map(({ created_at, ...issue }) => ({
          gameId:
            issue.season !== null && issue.kind !== null && issue.seq !== null
              ? `${issue.season}-${issue.kind}-${issue.seq}`
              : null,
          ...issue,
          createdAt: created_at.toISOString(),
        })),
      });
    },
  );
};
