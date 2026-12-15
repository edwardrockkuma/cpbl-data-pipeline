// Response envelopes shared by every route, plus their JSON Schemas.
//
// Success: { data, attribution }. Error: { error: { code, message } }.
// The schemas are registered once on the app (addSchema) and referenced by
// $id from each route, so validation, serialization and the OpenAPI document
// all read the same definition (D7).

import { ATTRIBUTION } from "./attribution.js";

export type ErrorBody = { error: { code: string; message: string } };
export type Envelope<T> = { data: T; attribution: string };

export function errorBody(code: string, message: string): ErrorBody {
  return { error: { code, message } };
}

// An error a route raises on purpose (unknown season, missing player). The
// shared error handler sends its code and message as they are; everything
// else gets a code derived from the status (see errorCodeForStatus).
// Fields are declared explicitly rather than as constructor parameter
// properties: those are not erasable syntax (tsconfig erasableSyntaxOnly).
export class HttpError extends Error {
  readonly statusCode: number;
  readonly code: string;

  constructor(statusCode: number, code: string, message: string) {
    super(message);
    this.name = "HttpError";
    this.statusCode = statusCode;
    this.code = code;
  }
}

export function httpError(statusCode: number, code: string, message: string): HttpError {
  return new HttpError(statusCode, code, message);
}

/** 404 NOT_FOUND for a player id that core.player does not have. */
export function playerNotFoundError(playerId: string): HttpError {
  return httpError(404, "NOT_FOUND", `Player ${playerId} not found`);
}

/** 400 UNKNOWN_SEASON: the season has no loaded games of any kind. */
export function unknownSeasonError(season: number): HttpError {
  return httpError(400, "UNKNOWN_SEASON", `Season ${season} has no loaded games`);
}

// Stable public codes for client errors Fastify raises itself, so its
// internal FST_ERR_* codes never become part of the API contract.
export function errorCodeForStatus(status: number): string {
  switch (status) {
    case 400:
      return "BAD_REQUEST";
    case 404:
      return "NOT_FOUND";
    case 415:
      return "UNSUPPORTED_MEDIA_TYPE";
    default:
      return "CLIENT_ERROR";
  }
}

export function ok<T>(data: T): Envelope<T> {
  return { data, attribution: ATTRIBUTION };
}

export const errorResponseSchema = {
  $id: "ErrorResponse",
  type: "object",
  required: ["error"],
  additionalProperties: false,
  properties: {
    error: {
      type: "object",
      required: ["code", "message"],
      additionalProperties: false,
      properties: {
        code: {
          type: "string",
          examples: ["BAD_REQUEST", "UNKNOWN_SEASON", "NOT_FOUND", "INTERNAL_ERROR", "DATA_NOT_READY"],
        },
        message: { type: "string" },
      },
    },
  },
} as const;

const errorRef = { $ref: "ErrorResponse#" } as const;

// Error responses every route documents. 404 is included because the
// not-found handler answers for any path, including typos of real routes;
// 503 (DATA_NOT_READY) because every route reads tables that do not exist
// until the pipeline's first run.
export const errorResponses = { 400: errorRef, 404: errorRef, 500: errorRef, 503: errorRef } as const;

// Wraps a route's data schema in the success envelope.
export function envelope<S extends object>(data: S) {
  return {
    type: "object",
    required: ["data", "attribution"],
    additionalProperties: false,
    properties: {
      data,
      attribution: { type: "string", const: ATTRIBUTION },
    },
  } as const;
}
