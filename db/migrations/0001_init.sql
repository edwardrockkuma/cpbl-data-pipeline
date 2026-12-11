CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS stats;

CREATE TABLE IF NOT EXISTS raw.schema_migration (
    filename text PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS raw.ingested_asset (
    id bigserial PRIMARY KEY,
    release_tag text NOT NULL,
    asset_name text NOT NULL,
    published_at timestamptz NOT NULL,
    sha256 text NOT NULL,
    game_count int NOT NULL,
    rejected_count int NOT NULL,
    issue_count int NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (release_tag, asset_name)
);

CREATE TABLE IF NOT EXISTS raw.data_quality_issue (
    id bigserial PRIMARY KEY,
    asset_id bigint REFERENCES raw.ingested_asset(id) ON DELETE CASCADE,
    season int,
    kind text,
    seq int,
    severity text NOT NULL CHECK (severity IN ('error', 'warning')),
    issue_type text NOT NULL,
    detail jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS core.game (
    id bigserial PRIMARY KEY,
    season int NOT NULL,
    kind text NOT NULL,
    seq int NOT NULL,
    date timestamp,
    stadium text,
    away_team_id text,
    away_team text,
    home_team_id text,
    home_team text,
    away_line int[],
    home_line int[],
    source_asset_id bigint REFERENCES raw.ingested_asset(id),
    source_published_at timestamptz NOT NULL,
    UNIQUE (season, kind, seq)
);

CREATE TABLE IF NOT EXISTS core.player (
    player_id text PRIMARY KEY,
    name text NOT NULL
);

CREATE TABLE IF NOT EXISTS core.player_name (
    player_id text NOT NULL REFERENCES core.player(player_id) ON DELETE CASCADE,
    name text NOT NULL,
    first_seen_game_id bigint REFERENCES core.game(id) ON DELETE SET NULL,
    PRIMARY KEY (player_id, name)
);

CREATE TABLE IF NOT EXISTS core.batting_box (
    game_id bigint NOT NULL REFERENCES core.game(id) ON DELETE CASCADE,
    side text NOT NULL CHECK (side IN ('away', 'home')),
    player_id text NOT NULL,
    order_no int,
    pa int NOT NULL DEFAULT 0,
    ab int NOT NULL DEFAULT 0,
    r int NOT NULL DEFAULT 0,
    h int NOT NULL DEFAULT 0,
    doubles int NOT NULL DEFAULT 0,
    triples int NOT NULL DEFAULT 0,
    hr int NOT NULL DEFAULT 0,
    rbi int NOT NULL DEFAULT 0,
    bb int NOT NULL DEFAULT 0,
    ibb int NOT NULL DEFAULT 0,
    hbp int NOT NULL DEFAULT 0,
    so int NOT NULL DEFAULT 0,
    sh int NOT NULL DEFAULT 0,
    sf int NOT NULL DEFAULT 0,
    gidp int NOT NULL DEFAULT 0,
    sb int NOT NULL DEFAULT 0,
    cs int NOT NULL DEFAULT 0,
    e int NOT NULL DEFAULT 0,
    PRIMARY KEY (game_id, side, player_id)
);

CREATE TABLE IF NOT EXISTS core.pitching_box (
    game_id bigint NOT NULL REFERENCES core.game(id) ON DELETE CASCADE,
    side text NOT NULL CHECK (side IN ('away', 'home')),
    player_id text NOT NULL,
    order_no int,
    ip_outs int NOT NULL DEFAULT 0,
    np int NOT NULL DEFAULT 0,
    bf int NOT NULL DEFAULT 0,
    h int NOT NULL DEFAULT 0,
    hr int NOT NULL DEFAULT 0,
    bb int NOT NULL DEFAULT 0,
    ibb int NOT NULL DEFAULT 0,
    hb int NOT NULL DEFAULT 0,
    so int NOT NULL DEFAULT 0,
    wp int NOT NULL DEFAULT 0,
    bk int NOT NULL DEFAULT 0,
    r int NOT NULL DEFAULT 0,
    er int NOT NULL DEFAULT 0,
    PRIMARY KEY (game_id, side, player_id)
);

CREATE TABLE IF NOT EXISTS core.plate_appearance (
    id bigserial PRIMARY KEY,
    game_id bigint NOT NULL REFERENCES core.game(id) ON DELETE CASCADE,
    side text NOT NULL CHECK (side IN ('away', 'home')),
    seq_in_game int NOT NULL,
    inning int,
    pa_round int,
    pa_order int,
    is_ph bool,
    batter_name text,
    batter_id text,
    batter_hand text,
    pitcher_name text,
    pitcher_id text,
    pitcher_hand text,
    catcher_name text,
    catcher_id text,
    fielder_names text[],
    outs int,
    bases int,
    balls int,
    strikes int,
    away_score int,
    home_score int,
    end_outs int,
    end_bases int,
    end_away_score int,
    end_home_score int,
    result text,
    rbi int,
    location_code text,
    trajectory text,
    hardness text,
    home_we numeric,
    re numeric,
    wpa numeric,
    re24 numeric
);

CREATE TABLE IF NOT EXISTS core.pitch (
    id bigserial PRIMARY KEY,
    pa_id bigint NOT NULL REFERENCES core.plate_appearance(id) ON DELETE CASCADE,
    seq_in_pa int NOT NULL,
    pitch_code text,
    pitch_type text,
    velocity numeric,
    coord_x numeric,
    coord_y numeric,
    is_strike bool,
    is_ball bool,
    in_play bool,
    pitcher_name text,
    pitcher_id text
);

CREATE TABLE IF NOT EXISTS core.pa_event (
    id bigserial PRIMARY KEY,
    pa_id bigint NOT NULL REFERENCES core.plate_appearance(id) ON DELETE CASCADE,
    seq_in_pa int NOT NULL,
    type text NOT NULL,
    detail jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE IF NOT EXISTS core.runner (
    id bigserial PRIMARY KEY,
    pa_id bigint NOT NULL REFERENCES core.plate_appearance(id) ON DELETE CASCADE,
    event_seq_in_pa int,
    type text,
    runner_name text,
    is_out bool,
    scored bool,
    is_rbi bool,
    is_er bool,
    er_pitcher_name text
);
