import { Kysely, PostgresDialect, type ColumnType } from "kysely";
import pg from "pg";

// The API never writes. Declaring every column as ColumnType<T, never, never>
// makes insertInto / updateTable fail to type-check, so read-only is enforced
// by the compiler, not only by convention.
type ReadOnly<T> = ColumnType<T, never, never>;

// Notes on types as node-postgres returns them:
// - bigint / bigserial / count(*) come back as strings (they can exceed 2^53);
//   cast to int in SQL when a JS number is wanted.
// - timestamptz comes back as a Date.
// - timestamp (without time zone) comes back as the raw string, e.g.
//   "2026-03-28 18:35:00": see the type parser in createDb.
// - numeric comes back as a string; cast to float8 in SQL for a JS number.
// - double precision comes back as a number.

export interface IngestedAssetTable {
  id: ReadOnly<string>;
  release_tag: ReadOnly<string>;
  asset_name: ReadOnly<string>;
  published_at: ReadOnly<Date>;
}

export interface GameTable {
  id: ReadOnly<string>;
  season: ReadOnly<number>;
  kind: ReadOnly<string>;
  seq: ReadOnly<number>;
  // timestamp without time zone, CPBL local time (Asia/Taipei); a raw
  // string because of the type parser registered in createDb.
  date: ReadOnly<string | null>;
  stadium: ReadOnly<string | null>;
  away_team_id: ReadOnly<string | null>;
  away_team: ReadOnly<string | null>;
  home_team_id: ReadOnly<string | null>;
  home_team: ReadOnly<string | null>;
  away_line: ReadOnly<number[] | null>;
  home_line: ReadOnly<number[] | null>;
  source_asset_id: ReadOnly<string | null>;
  source_published_at: ReadOnly<Date>;
}

export interface PlayerTable {
  player_id: ReadOnly<string>;
  name: ReadOnly<string>;
}

// Every name a player has appeared under (renames, typos fixed upstream).
// first_seen_game_id is the core.game id where the name first appeared;
// null if that game was deleted.
export interface PlayerNameTable {
  player_id: ReadOnly<string>;
  name: ReadOnly<string>;
  // bigint, so node-postgres returns it as a string.
  first_seen_game_id: ReadOnly<string | null>;
}

type SeasonKey = {
  season: ReadOnly<number>;
  kind: ReadOnly<string>;
  player_id: ReadOnly<string>;
};

export interface BattingSeasonTable extends SeasonKey {
  g: ReadOnly<number>;
  pa: ReadOnly<number>;
  ab: ReadOnly<number>;
  r: ReadOnly<number>;
  h: ReadOnly<number>;
  singles: ReadOnly<number>;
  doubles: ReadOnly<number>;
  triples: ReadOnly<number>;
  hr: ReadOnly<number>;
  tb: ReadOnly<number>;
  rbi: ReadOnly<number>;
  bb: ReadOnly<number>;
  ibb: ReadOnly<number>;
  hbp: ReadOnly<number>;
  so: ReadOnly<number>;
  sh: ReadOnly<number>;
  sf: ReadOnly<number>;
  gidp: ReadOnly<number>;
  sb: ReadOnly<number>;
  cs: ReadOnly<number>;
  avg: ReadOnly<number | null>;
  obp: ReadOnly<number | null>;
  slg: ReadOnly<number | null>;
  ops: ReadOnly<number | null>;
  iso: ReadOnly<number | null>;
  babip: ReadOnly<number | null>;
  k_pct: ReadOnly<number | null>;
  bb_pct: ReadOnly<number | null>;
  woba: ReadOnly<number | null>;
}

export interface PitchingSeasonTable extends SeasonKey {
  g: ReadOnly<number>;
  ip_outs: ReadOnly<number>;
  bf: ReadOnly<number>;
  np: ReadOnly<number>;
  h: ReadOnly<number>;
  hr: ReadOnly<number>;
  bb: ReadOnly<number>;
  ibb: ReadOnly<number>;
  hb: ReadOnly<number>;
  so: ReadOnly<number>;
  r: ReadOnly<number>;
  er: ReadOnly<number>;
  ip: ReadOnly<number>;
  era: ReadOnly<number | null>;
  whip: ReadOnly<number | null>;
  k_pct: ReadOnly<number | null>;
  bb_pct: ReadOnly<number | null>;
  k_minus_bb_pct: ReadOnly<number | null>;
  fip: ReadOnly<number | null>;
  babip: ReadOnly<number | null>;
}

export interface PitchArsenalTable extends SeasonKey {
  pitch_type: ReadOnly<string>;
  pitches: ReadOnly<number>;
  usage_pct: ReadOnly<number>;
  avg_velo: ReadOnly<number | null>;
  max_velo: ReadOnly<number | null>;
  swings: ReadOnly<number>;
  whiffs: ReadOnly<number>;
  whiff_pct: ReadOnly<number | null>;
}

export interface ZoneSplitTable extends SeasonKey {
  role: ReadOnly<"pitcher" | "batter">;
  zone: ReadOnly<number>;
  pitches: ReadOnly<number>;
  swings: ReadOnly<number>;
  whiffs: ReadOnly<number>;
}

export interface QualifiedTable {
  season: ReadOnly<number>;
  kind: ReadOnly<string>;
  team_games: ReadOnly<number>;
  min_pa: ReadOnly<number>;
  min_ip: ReadOnly<number>;
}

export interface DataQualityIssueTable {
  id: ReadOnly<string>;
  asset_id: ReadOnly<string | null>;
  // NULL season / kind / seq: an asset-level (structural) issue.
  season: ReadOnly<number | null>;
  kind: ReadOnly<string | null>;
  seq: ReadOnly<number | null>;
  severity: ReadOnly<"error" | "warning">;
  issue_type: ReadOnly<string>;
  detail: ReadOnly<Record<string, unknown>>;
  created_at: ReadOnly<Date>;
}

type BoxKey = {
  game_id: ReadOnly<string>;
  side: ReadOnly<"away" | "home">;
  player_id: ReadOnly<string>;
  order_no: ReadOnly<number | null>;
};

export interface BattingBoxTable extends BoxKey {
  pa: ReadOnly<number>;
  ab: ReadOnly<number>;
  r: ReadOnly<number>;
  h: ReadOnly<number>;
  doubles: ReadOnly<number>;
  triples: ReadOnly<number>;
  hr: ReadOnly<number>;
  rbi: ReadOnly<number>;
  bb: ReadOnly<number>;
  ibb: ReadOnly<number>;
  hbp: ReadOnly<number>;
  so: ReadOnly<number>;
  sh: ReadOnly<number>;
  sf: ReadOnly<number>;
  gidp: ReadOnly<number>;
  sb: ReadOnly<number>;
  cs: ReadOnly<number>;
  e: ReadOnly<number>;
}

export interface PitchingBoxTable extends BoxKey {
  ip_outs: ReadOnly<number>;
  np: ReadOnly<number>;
  bf: ReadOnly<number>;
  h: ReadOnly<number>;
  hr: ReadOnly<number>;
  bb: ReadOnly<number>;
  ibb: ReadOnly<number>;
  hb: ReadOnly<number>;
  so: ReadOnly<number>;
  r: ReadOnly<number>;
  er: ReadOnly<number>;
}

// Only the columns the API reads are declared.
export interface PlateAppearanceTable {
  id: ReadOnly<string>;
  game_id: ReadOnly<string>;
  // The batting side: away bats in the top half, home in the bottom.
  side: ReadOnly<"away" | "home">;
  // Order within the side's list of PAs, not across the whole game.
  seq_in_game: ReadOnly<number>;
  inning: ReadOnly<number | null>;
  batter_name: ReadOnly<string | null>;
  batter_id: ReadOnly<string | null>;
  pitcher_name: ReadOnly<string | null>;
  pitcher_id: ReadOnly<string | null>;
  outs: ReadOnly<number | null>;
  bases: ReadOnly<number | null>;
  balls: ReadOnly<number | null>;
  strikes: ReadOnly<number | null>;
  away_score: ReadOnly<number | null>;
  home_score: ReadOnly<number | null>;
  end_outs: ReadOnly<number | null>;
  end_bases: ReadOnly<number | null>;
  end_away_score: ReadOnly<number | null>;
  end_home_score: ReadOnly<number | null>;
  result: ReadOnly<string | null>;
  rbi: ReadOnly<number | null>;
  // numeric: strings from node-postgres.
  re24: ReadOnly<string | null>;
  wpa: ReadOnly<string | null>;
}

export interface PitchTable {
  id: ReadOnly<string>;
  pa_id: ReadOnly<string>;
  // Index among the PA's events (pitches, substitutions, base events), so
  // pitch numbers within a PA can have gaps.
  seq_in_pa: ReadOnly<number>;
  pitch_code: ReadOnly<string | null>;
  pitch_type: ReadOnly<string | null>;
  // numeric: strings from node-postgres.
  velocity: ReadOnly<string | null>;
  coord_x: ReadOnly<string | null>;
  coord_y: ReadOnly<string | null>;
}

// Only the tables a route reads are declared.
export interface Database {
  "raw.ingested_asset": IngestedAssetTable;
  "raw.data_quality_issue": DataQualityIssueTable;
  "core.batting_box": BattingBoxTable;
  "core.pitching_box": PitchingBoxTable;
  "core.plate_appearance": PlateAppearanceTable;
  "core.pitch": PitchTable;
  "core.game": GameTable;
  "core.player": PlayerTable;
  "core.player_name": PlayerNameTable;
  "stats.batting_season": BattingSeasonTable;
  "stats.pitching_season": PitchingSeasonTable;
  "stats.pitch_arsenal": PitchArsenalTable;
  "stats.zone_split": ZoneSplitTable;
  "stats.qualified": QualifiedTable;
}

// OID 1114 is timestamp without time zone. By default node-postgres parses it
// into a JS Date in the process's local time zone, and the JSON then shows
// it as UTC: on a machine set to Asia/Taipei a 18:35 start would come out as
// 10:35Z, eight hours off. Keeping the raw string makes the value independent of the
// machine's TZ. The parser is global to the pg module, so it applies to
// every pool in the process.
const TIMESTAMP_OID = 1114;

export function createDb(databaseUrl: string): Kysely<Database> {
  pg.types.setTypeParser(TIMESTAMP_OID, (value) => value);
  return new Kysely<Database>({
    dialect: new PostgresDialect({
      // The pool connects lazily, on the first query.
      pool: new pg.Pool({ connectionString: databaseUrl, max: 10 }),
    }),
  });
}
