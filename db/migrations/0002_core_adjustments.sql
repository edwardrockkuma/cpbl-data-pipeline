-- Upstream box scores have no wild pitch / balk counts; 0001 declared columns
-- that can never be filled. 0001 is already applied on dev databases, so it is
-- corrected here instead of being edited.
ALTER TABLE core.pitching_box DROP COLUMN IF EXISTS wp;
ALTER TABLE core.pitching_box DROP COLUMN IF EXISTS bk;

-- core.player.name is the name as of the newest game seen; name_as_of is that
-- game's date, so reloading an older release cannot revert a rename.
ALTER TABLE core.player ADD COLUMN IF NOT EXISTS name_as_of timestamp;

-- A game's core rows and issues reference raw.ingested_asset, and load_game
-- commits per game, so the asset row must exist before its games are loaded.
-- completed_at marks "fully processed": NULL means a crash left it half done
-- and the asset is retried.
ALTER TABLE raw.ingested_asset ADD COLUMN IF NOT EXISTS completed_at timestamptz;
