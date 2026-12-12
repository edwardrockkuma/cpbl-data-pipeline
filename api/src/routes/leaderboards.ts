import type { FastifyPluginAsync } from "fastify";
import type { Kysely } from "kysely";
import type { Database } from "../db.js";
import { assertSeasonExists, qualifiedThresholds } from "../lookups.js";
import { kindParam, limitParam, orderParam, seasonParam, type Kind } from "../params.js";
import { envelope, errorResponses, ok } from "../responses.js";
import { minOutsFromInnings, minPlateAppearances } from "../thresholds.js";
import {
  battingSelect,
  battingStatsProperties,
  objectSchema,
  pitchingSelect,
  pitchingStatsProperties,
} from "../stat-columns.js";

// Upper bound for minPA / minIP. No season comes near it (a full CPBL
// regular season is about 120 team games, 372 PA to qualify); it keeps
// Infinity and 1e309 out, which would otherwise reach the query.
const MAX_THRESHOLD = 10000;

// sort values (the public names) -> columns. Only keys of these objects pass
// the querystring enum, and the column comes from here, never from the
// request string itself.
const BATTING_SORT = {
  woba: "b.woba",
  ops: "b.ops",
  avg: "b.avg",
  obp: "b.obp",
  slg: "b.slg",
  iso: "b.iso",
  babip: "b.babip",
  k_pct: "b.k_pct",
  bb_pct: "b.bb_pct",
  pa: "b.pa",
} as const;

const PITCHING_SORT = {
  fip: "p.fip",
  era: "p.era",
  whip: "p.whip",
  k_pct: "p.k_pct",
  bb_pct: "p.bb_pct",
  k_minus_bb_pct: "p.k_minus_bb_pct",
  ip: "p.ip",
} as const;

type Order = "asc" | "desc";

type BattingQuery = {
  season: number;
  kind: Kind;
  sort: keyof typeof BATTING_SORT;
  order: Order;
  minPA?: number;
  limit: number;
};

type PitchingQuery = {
  season: number;
  kind: Kind;
  sort: keyof typeof PITCHING_SORT;
  order: Order;
  minIP?: number;
  limit: number;
};

const leaderRowBase = {
  playerId: { type: "string" },
  // core.player is joined with a left join, so a stats row whose player is
  // missing from core.player still shows up, with a null name.
  name: { type: ["string", "null"] },
} as const;

const leaderboardSchema = (
  summary: string,
  description: string,
  sortKeys: string[],
  defaultSort: string,
  defaultOrder: Order,
  minParam: Record<string, unknown>,
  statsProperties: Record<string, unknown>,
) => ({
  summary,
  description,
  tags: ["leaderboards"],
  querystring: {
    type: "object",
    additionalProperties: false,
    required: ["season"],
    properties: {
      season: seasonParam,
      kind: kindParam,
      sort: { type: "string", enum: sortKeys, default: defaultSort },
      order: orderParam(defaultOrder),
      ...minParam,
      limit: limitParam,
    },
  },
  response: {
    200: envelope({ type: "array", items: objectSchema({ ...leaderRowBase, ...statsProperties }) }),
    ...errorResponses,
  },
});

export const leaderboardsRoutes: FastifyPluginAsync<{ db: Kysely<Database> }> = async (app, { db }) => {
  app.get<{ Querystring: BattingQuery }>(
    "/leaderboards/batting",
    {
      schema: leaderboardSchema(
        "Batting leaderboard",
        "Batters of one season and kind with at least minPA plate appearances, sorted by one stat. " +
          "bbPct excludes intentional walks (official CPBL batting definition).",
        Object.keys(BATTING_SORT),
        "woba",
        "desc",
        {
          minPA: {
            type: "number",
            minimum: 0,
            maximum: MAX_THRESHOLD,
            description:
              "Minimum plate appearances (>=); a fraction rounds up (9.3 means at least 10 PA). " +
              "Defaults to the qualified threshold of the season and kind (team games x 3.1), " +
              "or 0 when there is none.",
          },
        },
        battingStatsProperties,
      ),
    },
    async (request) => {
      const q = request.query;
      await assertSeasonExists(db, q.season);
      const minPA = q.minPA ?? (await qualifiedThresholds(db, q.season, q.kind)).minPA;
      const rows = await db
        .selectFrom("stats.batting_season as b")
        .leftJoin("core.player as pl", "pl.player_id", "b.player_id")
        .select(["b.player_id as playerId", "pl.name", ...battingSelect])
        .where("b.season", "=", q.season)
        .where("b.kind", "=", q.kind)
        // pa is int: a fractional parameter would be a PostgreSQL error.
        .where("b.pa", ">=", minPlateAppearances(minPA))
        .orderBy(BATTING_SORT[q.sort], (ob) => (q.order === "desc" ? ob.desc() : ob.asc()).nullsLast())
        .orderBy("b.player_id")
        .limit(q.limit)
        .execute();
      return ok(rows);
    },
  );

  app.get<{ Querystring: PitchingQuery }>(
    "/leaderboards/pitching",
    {
      schema: leaderboardSchema(
        "Pitching leaderboard",
        "Pitchers of one season and kind with at least minIP innings, sorted by one stat. " +
          "bbPct includes intentional walks (official CPBL pitching definition).",
        Object.keys(PITCHING_SORT),
        "fip",
        "asc",
        {
          minIP: {
            type: "number",
            minimum: 0,
            maximum: MAX_THRESHOLD,
            description:
              "Minimum innings pitched (>=) as a plain decimal, not box-score notation: 10.1 is " +
              "10.1 innings, not 10 1/3. It is converted to outs, rounding up (10.1 IP = 30.3 " +
              "outs, so at least 31 outs). Defaults to the qualified threshold of the season and " +
              "kind (one inning per team game), or 0 when there is none.",
          },
        },
        pitchingStatsProperties,
      ),
    },
    async (request) => {
      const q = request.query;
      await assertSeasonExists(db, q.season);
      const minIP = q.minIP ?? (await qualifiedThresholds(db, q.season, q.kind)).minIP;
      const rows = await db
        .selectFrom("stats.pitching_season as p")
        .leftJoin("core.player as pl", "pl.player_id", "p.player_id")
        .select(["p.player_id as playerId", "pl.name", ...pitchingSelect])
        .where("p.season", "=", q.season)
        .where("p.kind", "=", q.kind)
        // Compare whole outs, not the float ip column: ip = ip_outs / 3 is
        // inexact (20 outs = 6.666...). ip_outs is int, so the threshold is
        // rounded up to whole outs first (see thresholds.ts).
        .where("p.ip_outs", ">=", minOutsFromInnings(minIP))
        .orderBy(PITCHING_SORT[q.sort], (ob) => (q.order === "desc" ? ob.desc() : ob.asc()).nullsLast())
        .orderBy("p.player_id")
        .limit(q.limit)
        .execute();
      return ok(rows);
    },
  );
};
