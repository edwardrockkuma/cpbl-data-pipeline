import type { FastifyPluginAsync } from "fastify";
import { kindParam, seasonParam, type Kind } from "../params.js";
import { envelope, errorResponses, httpError, ok } from "../responses.js";
import {
  BATTING_METRICS,
  PITCHING_METRICS,
  type percentileService,
} from "../services/percentileService.js";
import { objectSchema } from "../stat-columns.js";
import { playerParamsSchema } from "./players.js";

const metricRankSchema = objectSchema({
  value: { type: ["number", "null"] },
  percentile: {
    type: ["integer", "null"],
    description: "0-99; null when the value or the comparison pool has no data",
  },
});

const sectionSchema = (metricNames: readonly string[]) =>
  objectSchema({
    qualified: {
      type: "boolean",
      description: "Whether the player meets the season's qualification threshold",
    },
    poolSize: { type: "integer", minimum: 0, description: "Qualified players ranked against" },
    metrics: objectSchema(Object.fromEntries(metricNames.map((m) => [m, metricRankSchema]))),
  });

const percentilesSchema = objectSchema({
  playerId: { type: "string" },
  name: { type: "string" },
  season: { type: "integer" },
  kind: { type: "string" },
  batting: { anyOf: [sectionSchema(BATTING_METRICS), { type: "null" }] },
  pitching: { anyOf: [sectionSchema(PITCHING_METRICS), { type: "null" }] },
  method: { type: "string", description: "How the percentile is computed" },
});

export const percentilesRoutes: FastifyPluginAsync<{
  service: ReturnType<typeof percentileService>;
}> = async (app, { service }) => {
  app.get<{ Params: { playerId: string }; Querystring: { season: number; kind: Kind } }>(
    "/players/:playerId/percentiles",
    {
      schema: {
        summary: "Player percentile ranks",
        description:
          "Where the player stands among the qualified players of the same season and kind, " +
          "per batting and pitching metric. A player below the threshold is still ranked and " +
          "flagged qualified: false.",
        tags: ["players"],
        params: playerParamsSchema,
        querystring: {
          type: "object",
          additionalProperties: false,
          required: ["season"],
          properties: { season: seasonParam, kind: kindParam },
        },
        response: { 200: envelope(percentilesSchema), ...errorResponses },
      },
    },
    async (request) => {
      const { playerId } = request.params;
      const { season, kind } = request.query;
      const result = await service.playerPercentiles(playerId, season, kind);
      switch (result.status) {
        case "unknown_player":
          throw httpError(404, "NOT_FOUND", `Player ${playerId} not found`);
        case "unknown_season":
          throw httpError(400, "UNKNOWN_SEASON", `Season ${season} has no loaded games`);
        case "ok":
          return ok(result.data);
      }
    },
  );
};
