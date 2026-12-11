-- League-wide constants per season, derived from regular-season games only
-- (decision D5): OBP-scaled wOBA weights, the FIP constant and the run
-- expectancy matrix they come from. Postseason stats reuse the same season's
-- row. double precision: these are derived estimates, not recorded counts, and
-- float8 round-trips the Python floats exactly.
CREATE TABLE IF NOT EXISTS stats.league_constants (
    season int PRIMARY KEY,
    ubb double precision NOT NULL,
    hbp double precision NOT NULL,
    single double precision NOT NULL,
    double double precision NOT NULL,
    triple double precision NOT NULL,
    hr double precision NOT NULL,
    scale double precision NOT NULL,
    lg_woba double precision NOT NULL,
    fip_constant double precision NOT NULL,
    -- {"outs,bases": RE}, e.g. {"0,0": 0.48, ...}; states with no PA are absent.
    re_matrix jsonb NOT NULL,
    computed_at timestamptz NOT NULL DEFAULT now()
);
