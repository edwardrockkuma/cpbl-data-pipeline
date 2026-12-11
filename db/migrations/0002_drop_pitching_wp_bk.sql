-- Upstream box scores have no wild pitch / balk counts; 0001 declared columns
-- that can never be filled. 0001 is already applied on dev databases, so it is
-- corrected here instead of being edited.
ALTER TABLE core.pitching_box DROP COLUMN IF EXISTS wp;
ALTER TABLE core.pitching_box DROP COLUMN IF EXISTS bk;
