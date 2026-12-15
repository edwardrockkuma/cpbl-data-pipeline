import swagger from "@fastify/swagger";
import swaggerUi from "@fastify/swagger-ui";
import Fastify, { type FastifyError, type FastifyInstance } from "fastify";
import type { Kysely } from "kysely";
import type { Database } from "./db.js";
import { errorBody, errorCodeForStatus, errorResponseSchema, HttpError, httpError } from "./responses.js";
import { dataQualityRoutes } from "./routes/dataQuality.js";
import { gamesRoutes } from "./routes/games.js";
import { leaderboardsRoutes } from "./routes/leaderboards.js";
import { percentilesRoutes } from "./routes/percentiles.js";
import { playersRoutes } from "./routes/players.js";
import { seasonsRoutes } from "./routes/seasons.js";
import { statsRepository } from "./repositories/statsRepository.js";
import { percentileService } from "./services/percentileService.js";
import { ATTRIBUTION } from "./attribution.js";

// PostgreSQL SQLSTATEs raised when the schema the API reads does not exist:
// 42P01 undefined_table, 3F000 invalid_schema_name. pg puts the SQLSTATE in
// err.code. Any other database error stays a generic 500.
const SCHEMA_MISSING_SQLSTATES = new Set(["42P01", "3F000"]);

function isSchemaMissing(err: unknown): boolean {
  if (typeof err !== "object" || err === null || !("code" in err)) return false;
  return typeof err.code === "string" && SCHEMA_MISSING_SQLSTATES.has(err.code);
}

// The own entries of a validated query or params object; none for anything
// else. Typed unknown rather than the any Object.entries gives.
function entriesOf(value: unknown): [string, unknown][] {
  return typeof value === "object" && value !== null ? Object.entries(value) : [];
}

export type AppDeps ={ db: Kysely<Database> };
export type AppOptions = { logger?: boolean };

// Builds the app without listening, so tests drive it with app.inject().
export function buildApp(deps: AppDeps, opts: AppOptions = {}): FastifyInstance {
  const app = Fastify({
    logger: opts.logger ?? false,
    ajv: {
      // Fastify's default (removeAdditional: true) silently drops unknown
      // query parameters, so a typo like ?minPa=50 for ?minPA=50 would be
      // ignored and return unfiltered data. With additionalProperties: false
      // in every querystring schema, unknown parameters are a 400 instead.
      customOptions: { removeAdditional: false },
    },
  });

  app.addSchema(errorResponseSchema);

  // Ajv 8 coerces "Infinity", "-Infinity" and "1e309" to +/-Infinity and
  // then skips minimum / maximum, which only run on finite numbers. Such a
  // value passes every number or integer schema and would reach PostgreSQL
  // as an error (a 500). This hook runs after validation, on every route,
  // and turns any non-finite number in the query or path into a 400.
  app.addHook("preHandler", async (request) => {
    for (const [part, values] of [
      ["querystring", request.query],
      ["params", request.params],
    ] as const) {
      for (const [key, value] of entriesOf(values)) {
        if (typeof value === "number" && !Number.isFinite(value)) {
          throw httpError(400, "BAD_REQUEST", `${part}/${key} must be a finite number`);
        }
      }
    }
  });

  // One handler shapes every error. Errors a route raises on purpose
  // (HttpError) keep their code; schema validation failures become 400;
  // other client errors Fastify raises (bad JSON, unsupported media type)
  // keep their status but get a code derived from it, never Fastify's
  // internal FST_ERR_* code; a missing schema (fresh database) is a 503
  // DATA_NOT_READY; anything else is a 500 whose details stay in the log,
  // so SQL errors never reach the client.
  app.setErrorHandler((err: FastifyError | HttpError, request, reply) => {
    if (err instanceof HttpError) {
      return reply.code(err.statusCode).send(errorBody(err.code, err.message));
    }
    if (err.validation) {
      return reply.code(400).send(errorBody("BAD_REQUEST", err.message));
    }
    const status = err.statusCode ?? 500;
    if (status >= 400 && status < 500) {
      return reply.code(status).send(errorBody(errorCodeForStatus(status), err.message));
    }
    if (isSchemaMissing(err)) {
      // A fresh database: the Airflow DAG has not applied the migrations
      // yet. Not a server bug, so a 503 that says what to do, not a 500.
      request.log.warn({ err }, "schema not created yet");
      return reply
        .code(503)
        .send(
          errorBody(
            "DATA_NOT_READY",
            "Data has not been loaded yet: enable the Airflow DAG rebas_release_sync and wait for its first run",
          ),
        );
    }
    request.log.error({ err }, "unhandled error");
    return reply.code(500).send(errorBody("INTERNAL_ERROR", "Internal server error"));
  });

  // Names the path only: the query string can carry values the caller did
  // not mean to have echoed back (tokens, personal data).
  app.setNotFoundHandler((request, reply) => {
    const queryStart = request.url.indexOf("?");
    const path = queryStart === -1 ? request.url : request.url.slice(0, queryStart);
    reply.code(404).send(errorBody("NOT_FOUND", `Route ${request.method} ${path} not found`));
  });

  // Swagger must be registered before the routes: it collects their schemas
  // through an onRoute hook.
  app.register(swagger, {
    openapi: {
      openapi: "3.1.0",
      info: {
        title: "CPBL stats API",
        version: "0.1.0",
        description: `Read-only CPBL game data and advanced stats. ${ATTRIBUTION}`,
      },
    },
    // Publish shared schemas under their $id (components.schemas.ErrorResponse)
    // instead of the default def-0, def-1 names.
    refResolver: {
      buildLocalReference: (json, _baseUri, _fragment, i) =>
        typeof json.$id === "string" ? json.$id : `def-${i}`,
    },
  });
  // Serves the interactive page at /docs and the document at /docs/json.
  app.register(swaggerUi, { routePrefix: "/docs" });

  app.register(seasonsRoutes, { db: deps.db });
  app.register(leaderboardsRoutes, { db: deps.db });
  app.register(playersRoutes, { db: deps.db });
  app.register(percentilesRoutes, { service: percentileService({ stats: statsRepository(deps.db) }) });
  app.register(gamesRoutes, { db: deps.db });
  app.register(dataQualityRoutes, { db: deps.db });

  return app;
}
