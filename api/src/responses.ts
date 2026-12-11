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
        code: { type: "string", examples: ["BAD_REQUEST", "NOT_FOUND", "INTERNAL_ERROR"] },
        message: { type: "string" },
      },
    },
  },
} as const;

const errorRef = { $ref: "ErrorResponse#" } as const;

// Error responses every route documents. 404 is included because the
// not-found handler answers for any path, including typos of real routes.
export const errorResponses = { 400: errorRef, 404: errorRef, 500: errorRef } as const;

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
