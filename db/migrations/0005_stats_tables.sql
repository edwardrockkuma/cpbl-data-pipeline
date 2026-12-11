-- Season tables served by the API, rebuilt by cpbl_pipeline.stats.refresh
-- (refresh_stats deletes and reinserts whole seasons in one transaction).
-- kind is core.game.kind: regular, challenge or taiwan_series; postseason
-- rows use the same season's regular-season stats.league_constants (D5).
--
-- Rates are double precision, NULL when their denominator is 0. They are
-- derived values, not recorded counts, and float8 reaches the Node API as a
-- JS number (node-postgres returns numeric as a string).

-- Counts are sums of core.batting_box per player (official scoring).
-- singles = h - doubles - triples - hr; tb = singles + 2*2B + 3*3B + 4*HR.
CREATE TABLE IF NOT EXISTS stats.batting_season (
    season int NOT NULL,
    kind text NOT NULL,
    player_id text NOT NULL,
    g int NOT NULL,
    pa int NOT NULL,
    ab int NOT NULL,
    r int NOT NULL,
    h int NOT NULL,
    singles int NOT NULL,
    doubles int NOT NULL,
    triples int NOT NULL,
    hr int NOT NULL,
    tb int NOT NULL,
    rbi int NOT NULL,
    bb int NOT NULL,       -- includes ibb
    ibb int NOT NULL,
    hbp int NOT NULL,
    so int NOT NULL,
    sh int NOT NULL,
    sf int NOT NULL,
    gidp int NOT NULL,
    sb int NOT NULL,
    cs int NOT NULL,
    avg double precision,
    obp double precision,
    slg double precision,
    ops double precision,
    iso double precision,
    babip double precision,
    k_pct double precision,
    bb_pct double precision,
    woba double precision,
    PRIMARY KEY (season, kind, player_id)
);

-- Counts are sums of core.pitching_box per player. bb includes ibb (as in the
-- box); FIP uses it as is (D5). babip is the only column not from the box:
-- the box has no SH / SF, so it is counted from core.plate_appearance rows
-- with this pitcher_id, classified by constants.RESULT_COUNTING.
CREATE TABLE IF NOT EXISTS stats.pitching_season (
    season int NOT NULL,
    kind text NOT NULL,
    player_id text NOT NULL,
    g int NOT NULL,
    ip_outs int NOT NULL,
    bf int NOT NULL,
    np int NOT NULL,
    h int NOT NULL,
    hr int NOT NULL,
    bb int NOT NULL,       -- includes ibb
    ibb int NOT NULL,
    hb int NOT NULL,
    so int NOT NULL,
    r int NOT NULL,
    er int NOT NULL,
    ip double precision NOT NULL,   -- ip_outs / 3, not the 6.2 notation
    era double precision,
    whip double precision,
    k_pct double precision,
    bb_pct double precision,
    k_minus_bb_pct double precision,
    fip double precision,
    babip double precision,
    PRIMARY KEY (season, kind, player_id)
);

-- Pitch mix per pitcher (core.pitch.pitcher_id). Only typed pitches get a
-- row, and usage_pct divides by the pitcher's typed pitches in that
-- season / kind, so a pitcher's usages sum to 1. pitch_type is upstream's
-- value as is (it includes 'SW', which is not in the upstream type list).
-- Velocities ignore NULLs. Swing / whiff code sets: constants.SWING_CODES /
-- WHIFF_CODES; whiff_pct = whiffs / swings, NULL without swings.
CREATE TABLE IF NOT EXISTS stats.pitch_arsenal (
    season int NOT NULL,
    kind text NOT NULL,
    player_id text NOT NULL,
    pitch_type text NOT NULL,
    pitches int NOT NULL,
    usage_pct double precision NOT NULL,
    avg_velo double precision,
    max_velo double precision,
    swings int NOT NULL,
    whiffs int NOT NULL,
    whiff_pct double precision,
    PRIMARY KEY (season, kind, player_id, pitch_type)
);

-- Pitch locations per zone (cpbl_pipeline.stats.zones.zone_of, pitcher's
-- view: 1-9 inside, 11-14 outside). role 'pitcher' keys on
-- core.pitch.pitcher_id, role 'batter' on the PA's batter_id; pitches
-- without coordinates, and NULL ids, are left out.
CREATE TABLE IF NOT EXISTS stats.zone_split (
    season int NOT NULL,
    kind text NOT NULL,
    player_id text NOT NULL,
    role text NOT NULL CHECK (role IN ('pitcher', 'batter')),
    zone int NOT NULL,
    pitches int NOT NULL,
    swings int NOT NULL,
    whiffs int NOT NULL,
    PRIMARY KEY (season, kind, player_id, role, zone)
);

-- Qualification thresholds behind the API's default minPA / minIP.
-- team_games is the most games played by any team in that season / kind
-- (teams can end a season a game or two apart; the leader's count is the
-- one the official "team games x 3.1" rule uses at season's end). Games
-- without team ids count for nobody.
CREATE TABLE IF NOT EXISTS stats.qualified (
    season int NOT NULL,
    kind text NOT NULL,
    team_games int NOT NULL,
    -- numeric * 3.1 is exact, then cast: 9.3, not 9.299999...
    min_pa double precision GENERATED ALWAYS AS ((team_games * 3.1)::double precision) STORED,
    min_ip int GENERATED ALWAYS AS (team_games) STORED,
    PRIMARY KEY (season, kind)
);
