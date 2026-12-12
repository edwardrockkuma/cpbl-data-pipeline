// Season stat columns as the API returns them: the Kysely select lists that
// rename stats.* snake_case columns to camelCase JSON keys, and the matching
// JSON Schemas. Leaderboards and /players/:playerId share both, so a player's
// season line and their leaderboard row always have the same fields.
//
// Every key selected here must also be in the schema: Fastify serializes with
// the response schema and silently drops properties it does not list.

const rate = { type: ["number", "null"] } as const;
// A non-negative count; games.ts uses it for box score rows too.
export const count = { type: "integer", minimum: 0 } as const;

// Select list for stats.batting_season aliased as "b".
export const battingSelect = [
  "b.g", "b.pa", "b.ab", "b.r", "b.h", "b.singles", "b.doubles", "b.triples", "b.hr", "b.tb",
  "b.rbi", "b.bb", "b.ibb", "b.hbp", "b.so", "b.sh", "b.sf", "b.gidp", "b.sb", "b.cs",
  "b.avg", "b.obp", "b.slg", "b.ops", "b.iso", "b.babip",
  "b.k_pct as kPct", "b.bb_pct as bbPct", "b.woba",
] as const;

export const battingStatsProperties = {
  g: count, pa: count, ab: count, r: count, h: count, singles: count, doubles: count,
  triples: count, hr: count, tb: count, rbi: count,
  bb: { ...count, description: "Walks, intentional walks included" },
  ibb: count, hbp: count, so: count, sh: count, sf: count, gidp: count, sb: count, cs: count,
  avg: rate, obp: rate, slg: rate, ops: rate, iso: rate, babip: rate,
  kPct: { ...rate, description: "SO / PA" },
  bbPct: {
    ...rate,
    description: "(BB - IBB) / PA: intentional walks excluded, as on the official CPBL batting table",
  },
  woba: { ...rate, description: "Weighted on-base average" },
} as const;

// Select list for stats.pitching_season aliased as "p".
export const pitchingSelect = [
  "p.g", "p.ip_outs as ipOuts", "p.ip", "p.bf", "p.np", "p.h", "p.hr", "p.bb", "p.ibb", "p.hb",
  "p.so", "p.r", "p.er", "p.era", "p.whip",
  "p.k_pct as kPct", "p.bb_pct as bbPct", "p.k_minus_bb_pct as kMinusBbPct", "p.fip", "p.babip",
] as const;

export const pitchingStatsProperties = {
  g: count,
  ipOuts: { ...count, description: "Outs recorded" },
  ip: { type: "number", minimum: 0, description: "Innings pitched as ipOuts / 3 (20 outs = 6.667, not 6.2)" },
  bf: count, np: count, h: count, hr: count,
  bb: { ...count, description: "Walks, intentional walks included" },
  ibb: count, hb: count, so: count, r: count, er: count,
  era: rate, whip: rate,
  kPct: { ...rate, description: "SO / BF" },
  bbPct: {
    ...rate,
    description: "BB / BF: intentional walks included, as on the official CPBL pitching table",
  },
  kMinusBbPct: { ...rate, description: "kPct - bbPct" },
  fip: { ...rate, description: "Fielding independent pitching" },
  babip: rate,
} as const;

export function objectSchema<P extends Record<string, unknown>>(properties: P) {
  return {
    type: "object",
    required: Object.keys(properties),
    additionalProperties: false,
    properties,
  } as const;
}
