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
  date: ReadOnly<Date | null>;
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

// Only the tables a route reads are declared; core.plate_appearance,
// core.pitch and friends are added when a route needs them.
export interface Database {
  "raw.ingested_asset": IngestedAssetTable;
  "core.game": GameTable;
  "core.player": PlayerTable;
  "core.player_name": PlayerNameTable;
  "stats.batting_season": BattingSeasonTable;
  "stats.pitching_season": PitchingSeasonTable;
  "stats.pitch_arsenal": PitchArsenalTable;
  "stats.zone_split": ZoneSplitTable;
  "stats.qualified": QualifiedTable;
}

export function createDb(databaseUrl: string): Kysely<Database> {
  return new Kysely<Database>({
    dialect: new PostgresDialect({
      // The pool connects lazily, on the first query.
      pool: new pg.Pool({ connectionString: databaseUrl, max: 10 }),
    }),
  });
}
