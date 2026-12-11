-- Postgres does not index referencing columns automatically. Replacing a game
-- (DELETE FROM core.game ... ON CASCADE) and clearing an asset's issues both
-- scan these child tables unless the FK columns are indexed. batting_box and
-- pitching_box are covered by their (game_id, ...) primary keys.
CREATE INDEX IF NOT EXISTS plate_appearance_game_id_idx ON core.plate_appearance (game_id);
CREATE INDEX IF NOT EXISTS pa_event_pa_id_idx ON core.pa_event (pa_id);
CREATE INDEX IF NOT EXISTS pitch_pa_id_idx ON core.pitch (pa_id);
CREATE INDEX IF NOT EXISTS runner_pa_id_idx ON core.runner (pa_id);
CREATE INDEX IF NOT EXISTS player_name_first_seen_game_id_idx ON core.player_name (first_seen_game_id);
CREATE INDEX IF NOT EXISTS game_source_asset_id_idx ON core.game (source_asset_id);
CREATE INDEX IF NOT EXISTS data_quality_issue_asset_id_idx ON raw.data_quality_issue (asset_id);
CREATE INDEX IF NOT EXISTS data_quality_issue_game_idx ON raw.data_quality_issue (season, kind, seq);
