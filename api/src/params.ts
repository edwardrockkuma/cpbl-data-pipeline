// Query parameter schemas shared by the stats routes.
//
// Validation is the first line against bad input: every parameter has a type,
// range or enum here, so anything that reaches a query is already a known
// value (Review Focus 5: bad parameters are a 400, never a 500 or SQL error).

// The one list of game kinds. Every schema, pattern and type that names the
// kinds derives from it, so adding a kind is a one-line change.
export const KINDS = ["regular", "challenge", "taiwan_series"] as const;
export type Kind = (typeof KINDS)[number];

// A kind in a response. The database column is plain text with no CHECK
// constraint, so rows read back are typed string (db.ts), not Kind; this
// schema documents the values the pipeline writes.
export const kindSchema = { type: "string", enum: KINDS } as const;

export const seasonParam = {
  type: "integer",
  minimum: 1990,
  maximum: 2100,
  description: "Season year; must have loaded games (see /seasons), otherwise 400 UNKNOWN_SEASON",
  examples: [2026],
} as const;

export const kindParam = {
  ...kindSchema,
  default: "regular",
  description: "Game kind",
} as const;

export const orderParam = (defaultOrder: "asc" | "desc") =>
  ({
    type: "string",
    enum: ["asc", "desc"],
    default: defaultOrder,
    description: "Sort direction; NULL values sort last either way, ties break by playerId",
  }) as const;

export const limitParam = {
  type: "integer",
  minimum: 1,
  maximum: 200,
  default: 50,
} as const;
