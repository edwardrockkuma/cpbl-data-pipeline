import type { FastifyPluginAsync } from "fastify";
import type { Kysely } from "kysely";
import type { Database } from "../db.js";
import { assertSeasonExists } from "../lookups.js";
import { KINDS, kindParam, kindSchema, seasonParam, type Kind } from "../params.js";
import { envelope, errorResponses, httpError, ok } from "../responses.js";
import { objectSchema } from "../stat-columns.js";
import { zoneOf } from "../zones.js";

type Db = Kysely<Database>;

// core.game.date as the API returns it: "2026-03-28 18:35:00" (the raw
// timestamp string, see createDb) becomes "2026-03-28T18:35:00". No offset:
// it is CPBL local time (Asia/Taipei), as recorded upstream.
function localDateTime(value: string | null): string | null {
  return value === null ? null : value.replace(" ", "T");
}

// Final score = sum of the line score. An inning without a number (null,
// e.g. the unplayed bottom of the ninth) adds nothing; no line at all is null.
function runs(line: readonly (number | null)[] | null): number | null {
  return line === null ? null : line.reduce<number>((sum, r) => sum + (r ?? 0), 0);
}

const gameIdSchema = {
  type: "string",
  description: "season-kind-seq, the game's natural key",
  examples: ["2026-regular-1"],
} as const;

const dateTimeSchema = {
  type: ["string", "null"],
  description:
    "Scheduled start in CPBL local time (Asia/Taipei), ISO 8601 without an offset; " +
    "null if upstream has no date",
  examples: ["2026-03-28T18:35:00"],
} as const;

const teamSummarySchema = objectSchema({
  teamId: { type: ["string", "null"] },
  name: { type: ["string", "null"] },
  runs: { type: ["integer", "null"], description: "Final score: the sum of the line score" },
});

const gameSummarySchema = objectSchema({
  gameId: gameIdSchema,
  season: { type: "integer" },
  kind: kindSchema,
  seq: { type: "integer", description: "Game number within the season and kind" },
  date: dateTimeSchema,
  stadium: { type: ["string", "null"] },
  away: teamSummarySchema,
  home: teamSummarySchema,
});

const nullableInt = { type: ["integer", "null"] } as const;
const nullableNumber = { type: ["number", "null"] } as const;
const nullableString = { type: ["string", "null"] } as const;
const count = { type: "integer", minimum: 0 } as const;

const battingRowSchema = objectSchema({
  orderNo: { ...nullableInt, description: "Batting order slot" },
  playerId: { type: "string" },
  name: { ...nullableString, description: "Current name (core.player)" },
  pa: count, ab: count, r: count, h: count, doubles: count, triples: count, hr: count, rbi: count,
  bb: { ...count, description: "Walks, intentional walks included" },
  ibb: count, hbp: count, so: count, sh: count, sf: count, gidp: count, sb: count, cs: count,
  e: { ...count, description: "Errors" },
});

const pitchingRowSchema = objectSchema({
  orderNo: { ...nullableInt, description: "Order of appearance" },
  playerId: { type: "string" },
  name: { ...nullableString, description: "Current name (core.player)" },
  ipOuts: { ...count, description: "Outs recorded" },
  np: { ...count, description: "Pitches" },
  bf: { ...count, description: "Batters faced" },
  h: count, hr: count,
  bb: { ...count, description: "Walks, intentional walks included" },
  ibb: count,
  hb: { ...count, description: "Hit batters" },
  so: count, r: count, er: count,
});

const teamDetailSchema = objectSchema({
  teamId: nullableString,
  name: nullableString,
  runs: teamSummarySchema.properties.runs,
  lineScore: {
    type: ["array", "null"],
    items: nullableInt,
    description: "Runs per inning, as recorded upstream",
  },
  batting: { type: "array", items: battingRowSchema },
  pitching: { type: "array", items: pitchingRowSchema },
});

const personSchema = objectSchema({
  id: { ...nullableString, description: "Player id; null when upstream's name did not match a box score row" },
  name: nullableString,
});

const pitchSchema = objectSchema({
  seqInPa: {
    type: "integer",
    description: "Position among the PA's events (pitches, substitutions, base events), so it can skip numbers",
  },
  pitchCode: { ...nullableString, description: "Upstream pitch result code (S, SW, B, F, H, ...)" },
  pitchType: { ...nullableString, description: "Upstream pitch type code (FF, SL, CH, ...)" },
  velocity: { ...nullableNumber, description: "km/h; null when not recorded" },
  x: {
    ...nullableNumber,
    description: "Horizontal location, pitcher's view, right positive, strike zone centre 0, units of about 0.5 cm",
  },
  y: { ...nullableNumber, description: "Vertical location, up positive, strike zone centre 0" },
  zone: {
    ...nullableInt,
    description:
      "Pitcher's view: 1-9 inside the strike zone (3x3, from upper left), 11-14 outside " +
      "(upper-left, upper-right, lower-left, lower-right); null without a location",
  },
});

const plateAppearanceSchema = objectSchema({
  inning: nullableInt,
  side: {
    type: "string",
    enum: ["away", "home"],
    description: "Batting side: away bats in the top half, home in the bottom",
  },
  seqInGame: { type: "integer", description: "Order within the batting side's PAs" },
  batter: personSchema,
  pitcher: personSchema,
  outs: { ...nullableInt, description: "Outs before the PA" },
  bases: { ...nullableInt, description: "Runners before the PA: 1st +1, 2nd +2, 3rd +4" },
  balls: { ...nullableInt, description: "Balls before the last pitch" },
  strikes: { ...nullableInt, description: "Strikes before the last pitch" },
  awayScore: { ...nullableInt, description: "Score before the PA" },
  homeScore: nullableInt,
  endOuts: { ...nullableInt, description: "Outs after the PA" },
  endBases: nullableInt,
  endAwayScore: { ...nullableInt, description: "Score after the PA" },
  endHomeScore: nullableInt,
  result: { ...nullableString, description: "Upstream result code, as is (1B, SO, GO, HR, ...)" },
  rbi: nullableInt,
  re24: { ...nullableNumber, description: "Run value of the PA (RE24), as recorded upstream" },
  wpa: { ...nullableNumber, description: "Win probability added, as recorded upstream" },
  pitches: { type: "array", items: pitchSchema },
});

const gameDetailSchema = objectSchema({
  ...gameSummarySchema.properties,
  away: teamDetailSchema,
  home: teamDetailSchema,
  plateAppearances: {
    type: "array",
    description: "Game order: inning, the top (away) half before the bottom (home), then order within the half",
    items: plateAppearanceSchema,
  },
});

// The game's natural key in one path segment. The pattern keeps anything else
// out of the query; the capture groups are parsed by parseGameId.
const GAME_ID_PATTERN = `^(\\d{4})-(${KINDS.join("|")})-(\\d{1,4})$`;

const GAME_ID_REGEX = new RegExp(GAME_ID_PATTERN);

function isKind(value: string): value is Kind {
  return KINDS.some((kind) => kind === value);
}

function parseGameId(gameId: string): { season: number; kind: Kind; seq: number } {
  const [, season, kind, seq] = GAME_ID_REGEX.exec(gameId) ?? [];
  if (season === undefined || kind === undefined || seq === undefined || !isKind(kind)) {
    // The params schema enforces GAME_ID_PATTERN, so reaching this means the
    // schema and this parser have drifted apart: a bug, hence a 500.
    throw new Error(`gameId ${gameId} passed the params schema but does not parse`);
  }
  return { season: Number(season), kind, seq: Number(seq) };
}

type ListQuery = { date?: string; season?: number; kind?: Kind };

// kindParam without its default: Ajv would fill kind in on every request,
// and the handler could no longer tell "?date=...&kind=..." (an error) from
// a plain "?date=...". The default is applied in the handler instead.
const { default: _defaultKind, ...kindNoDefault } = kindParam;

export const gamesRoutes: FastifyPluginAsync<{ db: Db }> = async (app, { db }) => {
  app.get<{ Querystring: ListQuery }>(
    "/games",
    {
      schema: {
        summary: "Games on a day or in a season",
        description:
          "Give either date (every kind of game that day) or season with an optional kind " +
          "(default regular); neither, or both date and season, is a 400. " +
          "Ordered by start time, then seq.",
        tags: ["games"],
        querystring: {
          type: "object",
          additionalProperties: false,
          properties: {
            date: {
              type: "string",
              format: "date",
              // format: date alone accepts year 0000, which PostgreSQL
              // rejects as out of range when bound (a 500). The year is held
              // to the same 1990-2100 range as seasonParam.
              pattern: "^(199\\d|20\\d\\d|2100)-",
              description: "Local date (Asia/Taipei), YYYY-MM-DD, year 1990-2100",
              examples: ["2026-03-28"],
            },
            season: seasonParam,
            kind: { ...kindNoDefault, description: "Game kind, with season only (default regular)" },
          },
        },
        response: { 200: envelope({ type: "array", items: gameSummarySchema }), ...errorResponses },
      },
    },
    async (request) => {
      const { date, season, kind } = request.query;
      if ((date === undefined) === (season === undefined)) {
        throw httpError(400, "BAD_REQUEST", "Give either date or season, not both and not neither");
      }
      if (date !== undefined && kind !== undefined) {
        throw httpError(400, "BAD_REQUEST", "kind can only be combined with season");
      }
      if (season !== undefined) await assertSeasonExists(db, season);

      let query = db
        .selectFrom("core.game as g")
        .select([
          "g.season", "g.kind", "g.seq", "g.date", "g.stadium",
          "g.away_team_id", "g.away_team", "g.away_line",
          "g.home_team_id", "g.home_team", "g.home_line",
        ])
        .orderBy("g.date", (ob) => ob.asc().nullsLast())
        .orderBy("g.seq");
      // Exactly one of date and season is set (checked above).
      if (season !== undefined) {
        query = query.where("g.season", "=", season).where("g.kind", "=", kind ?? "regular");
      } else if (date !== undefined) {
        // date is a timestamp in local time, so its date part is the local
        // day; the parameter is bound, never interpolated.
        query = query.where((eb) => eb(eb.cast("g.date", "date"), "=", date));
      }
      const rows = await query.execute();
      return ok(
        rows.map((g) => ({
          gameId: `${g.season}-${g.kind}-${g.seq}`,
          season: g.season,
          kind: g.kind,
          seq: g.seq,
          date: localDateTime(g.date),
          stadium: g.stadium,
          away: { teamId: g.away_team_id, name: g.away_team, runs: runs(g.away_line) },
          home: { teamId: g.home_team_id, name: g.home_team, runs: runs(g.home_line) },
        })),
      );
    },
  );

  app.get<{ Params: { gameId: string } }>(
    "/games/:gameId",
    {
      schema: {
        summary: "Box score and play-by-play of one game",
        description:
          "Game info, line scores, both teams' batting and pitching box scores, and every " +
          "plate appearance in game order with its pitches (type, velocity, location, zone).",
        tags: ["games"],
        params: {
          type: "object",
          required: ["gameId"],
          additionalProperties: false,
          properties: { gameId: { ...gameIdSchema, pattern: GAME_ID_PATTERN } },
        },
        querystring: { type: "object", additionalProperties: false, properties: {} },
        response: { 200: envelope(gameDetailSchema), ...errorResponses },
      },
    },
    async (request) => {
      const { gameId } = request.params;
      const key = parseGameId(gameId);
      const game = await db
        .selectFrom("core.game")
        .select([
          "id", "season", "kind", "seq", "date", "stadium",
          "away_team_id", "away_team", "away_line", "home_team_id", "home_team", "home_line",
        ])
        .where("season", "=", key.season)
        .where("kind", "=", key.kind)
        .where("seq", "=", key.seq)
        .executeTakeFirst();
      if (!game) throw httpError(404, "NOT_FOUND", `Game ${gameId} not found`);

      const [batting, pitching, pas, pitches] = await Promise.all([
        db
          .selectFrom("core.batting_box as b")
          .leftJoin("core.player as pl", "pl.player_id", "b.player_id")
          .select([
            "b.side", "b.order_no as orderNo", "b.player_id as playerId", "pl.name",
            "b.pa", "b.ab", "b.r", "b.h", "b.doubles", "b.triples", "b.hr", "b.rbi", "b.bb", "b.ibb",
            "b.hbp", "b.so", "b.sh", "b.sf", "b.gidp", "b.sb", "b.cs", "b.e",
          ])
          .where("b.game_id", "=", game.id)
          .orderBy("b.order_no", (ob) => ob.asc().nullsLast())
          .orderBy("b.player_id")
          .execute(),
        db
          .selectFrom("core.pitching_box as p")
          .leftJoin("core.player as pl", "pl.player_id", "p.player_id")
          .select([
            "p.side", "p.order_no as orderNo", "p.player_id as playerId", "pl.name",
            "p.ip_outs as ipOuts", "p.np", "p.bf", "p.h", "p.hr", "p.bb", "p.ibb", "p.hb", "p.so",
            "p.r", "p.er",
          ])
          .where("p.game_id", "=", game.id)
          .orderBy("p.order_no", (ob) => ob.asc().nullsLast())
          .orderBy("p.player_id")
          .execute(),
        db
          .selectFrom("core.plate_appearance as pa")
          .select((eb) => [
            "pa.id", "pa.inning", "pa.side", "pa.seq_in_game as seqInGame",
            "pa.batter_id", "pa.batter_name", "pa.pitcher_id", "pa.pitcher_name",
            "pa.outs", "pa.bases", "pa.balls", "pa.strikes",
            "pa.away_score as awayScore", "pa.home_score as homeScore",
            "pa.end_outs as endOuts", "pa.end_bases as endBases",
            "pa.end_away_score as endAwayScore", "pa.end_home_score as endHomeScore",
            "pa.result", "pa.rbi",
            // numeric comes back from node-postgres as a string; float8 is a
            // JS number. These are small decimals, so nothing is lost.
            eb.cast<number | null>("pa.re24", "float8").as("re24"),
            eb.cast<number | null>("pa.wpa", "float8").as("wpa"),
          ])
          .where("pa.game_id", "=", game.id)
          .orderBy("pa.inning", (ob) => ob.asc().nullsLast())
          // Top half (away batting) before the bottom half (home), spelled
          // out rather than relying on 'away' < 'home' alphabetically.
          .orderBy((eb) => eb.case().when("pa.side", "=", "away").then(0).else(1).end())
          .orderBy("pa.seq_in_game")
          .execute(),
        db
          .selectFrom("core.pitch as p")
          .innerJoin("core.plate_appearance as pa", "pa.id", "p.pa_id")
          .select((eb) => [
            "p.pa_id", "p.seq_in_pa as seqInPa", "p.pitch_code as pitchCode", "p.pitch_type as pitchType",
            eb.cast<number | null>("p.velocity", "float8").as("velocity"),
            eb.cast<number | null>("p.coord_x", "float8").as("x"),
            eb.cast<number | null>("p.coord_y", "float8").as("y"),
          ])
          .where("pa.game_id", "=", game.id)
          .orderBy("p.pa_id")
          .orderBy("p.seq_in_pa")
          .execute(),
      ]);

      const pitchesByPa = Map.groupBy(pitches, (p) => p.pa_id);
      const team = (side: "away" | "home") => ({
        teamId: side === "away" ? game.away_team_id : game.home_team_id,
        name: side === "away" ? game.away_team : game.home_team,
        runs: runs(side === "away" ? game.away_line : game.home_line),
        lineScore: side === "away" ? game.away_line : game.home_line,
        batting: batting.filter((b) => b.side === side).map(({ side: _, ...row }) => row),
        pitching: pitching.filter((p) => p.side === side).map(({ side: _, ...row }) => row),
      });

      return ok({
        gameId,
        season: game.season,
        kind: game.kind,
        seq: game.seq,
        date: localDateTime(game.date),
        stadium: game.stadium,
        away: team("away"),
        home: team("home"),
        plateAppearances: pas.map(({ id, batter_id, batter_name, pitcher_id, pitcher_name, ...pa }) => ({
          ...pa,
          batter: { id: batter_id, name: batter_name },
          pitcher: { id: pitcher_id, name: pitcher_name },
          pitches: (pitchesByPa.get(id) ?? []).map(({ pa_id: _, ...p }) => ({
            ...p,
            zone: zoneOf(p.x, p.y),
          })),
        })),
      });
    },
  );
};
