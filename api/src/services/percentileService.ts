import type { Kind } from "../params.js";
import { minOutsFromInnings, minPlateAppearances } from "../thresholds.js";

export const BATTING_METRICS = [
  "woba",
  "obp",
  "slg",
  "iso",
  "kPct",
  "bbPct",
  "babip",
] as const;
export const PITCHING_METRICS = [
  "fip",
  "era",
  "whip",
  "kPct",
  "bbPct",
] as const;
export type BattingMetric = (typeof BATTING_METRICS)[number];
export type PitchingMetric = (typeof PITCHING_METRICS)[number];

export type BattingLine = { pa: number } & Record<BattingMetric, number | null>;
export type PitchingLine = { ipOuts: number } & Record<
  PitchingMetric,
  number | null
>;

/** What the service needs from storage; the Kysely repository implements it. */
export interface StatsRepository {
  playerName(playerId: string): Promise<string | null>;
  seasonExists(season: number): Promise<boolean>;
  /** Both are 0 when the season and kind have no threshold row. */
  thresholds(
    season: number,
    kind: Kind,
  ): Promise<{ minPA: number; minIP: number }>;
  battingLine(
    playerId: string,
    season: number,
    kind: Kind,
  ): Promise<BattingLine | null>;
  pitchingLine(
    playerId: string,
    season: number,
    kind: Kind,
  ): Promise<PitchingLine | null>;
  /** Lines with pa >= minPa (whole plate appearances). */
  battingPool(
    season: number,
    kind: Kind,
    minPa: number,
  ): Promise<BattingLine[]>;
  /** Lines with ipOuts >= minOuts. */
  pitchingPool(
    season: number,
    kind: Kind,
    minOuts: number,
  ): Promise<PitchingLine[]>;
}

export type MetricRank = { value: number | null; percentile: number | null };
export type Section<M extends string> = {
  qualified: boolean;
  poolSize: number;
  metrics: Record<M, MetricRank>;
};
export type PlayerPercentiles = {
  playerId: string;
  name: string;
  season: number;
  kind: Kind;
  batting: Section<BattingMetric> | null;
  pitching: Section<PitchingMetric> | null;
  method: string;
};
export type PercentileResult =
  | { status: "ok"; data: PlayerPercentiles }
  | { status: "unknown_player" }
  | { status: "unknown_season" };

/**
 * Percentile rank of value in pool: floor(100 x (worse + 0.5 x ties) / n),
 * capped at 99. Null pool entries are dropped; returns null when value is null
 * or nothing is left to compare against.
 */
export function percentileRank(
  value: number | null,
  pool: readonly (number | null)[],
  lowerIsBetter: boolean,
): number | null {
  if (value === null) return null;
  const values = pool.filter((v): v is number => v !== null);
  if (values.length === 0) return null;
  let worse = 0;
  let ties = 0;
  for (const v of values) {
    if (v === value) ties++;
    else if (lowerIsBetter ? v > value : v < value) worse++;
  }
  // Capped so nobody reads as the 100th percentile.
  return Math.min(99, Math.floor((100 * (worse + 0.5 * ties)) / values.length));
}

const METHOD =
  "PR = floor(100 x (players worse + 0.5 x ties) / qualified players), capped at 99; pool = qualified players of the same season and kind; not the official CPBL formula";

// A batter strikes out less when better; for a pitcher only K% is better high.
const LOWER_IS_BETTER: ReadonlySet<string> = new Set([
  "batting:kPct",
  "pitching:fip",
  "pitching:era",
  "pitching:whip",
  "pitching:bbPct",
]);

function rankSection<M extends string, L extends Record<M, number | null>>(
  metricNames: readonly M[],
  side: "batting" | "pitching",
  line: L,
  pool: readonly L[],
  qualified: boolean,
): Section<M> {
  const metrics = {} as Record<M, MetricRank>;
  for (const m of metricNames) {
    metrics[m] = {
      value: line[m],
      percentile: percentileRank(
        line[m],
        pool.map((p) => p[m]),
        LOWER_IS_BETTER.has(`${side}:${m}`),
      ),
    };
  }
  return { qualified, poolSize: pool.length, metrics };
}

/**
 * Builds a player's percentile ranks for one season and kind. A player below
 * the qualification threshold is still ranked, against the qualified pool, and
 * flagged qualified: false.
 */
export function percentileService(deps: { stats: StatsRepository }) {
  const { stats } = deps;
  return {
    async playerPercentiles(
      playerId: string,
      season: number,
      kind: Kind,
    ): Promise<PercentileResult> {
      if (!(await stats.seasonExists(season)))
        return { status: "unknown_season" };
      const name = await stats.playerName(playerId);
      if (name === null) return { status: "unknown_player" };

      const { minPA, minIP } = await stats.thresholds(season, kind);
      const minPa = minPlateAppearances(minPA);
      const minOuts = minOutsFromInnings(minIP);
      const [battingLine, pitchingLine] = await Promise.all([
        stats.battingLine(playerId, season, kind),
        stats.pitchingLine(playerId, season, kind),
      ]);

      const batting = battingLine
        ? rankSection(
            BATTING_METRICS,
            "batting",
            battingLine,
            await stats.battingPool(season, kind, minPa),
            battingLine.pa >= minPa,
          )
        : null;
      const pitching = pitchingLine
        ? rankSection(
            PITCHING_METRICS,
            "pitching",
            pitchingLine,
            await stats.pitchingPool(season, kind, minOuts),
            pitchingLine.ipOuts >= minOuts,
          )
        : null;

      return {
        status: "ok",
        data: {
          playerId,
          name,
          season,
          kind,
          batting,
          pitching,
          method: METHOD,
        },
      };
    },
  };
}
