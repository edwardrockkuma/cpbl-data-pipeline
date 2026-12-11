from cpbl_pipeline.db import migrate


EXPECTED_SCHEMAS = {"raw", "core", "stats"}

EXPECTED_TABLES = {
    ("raw", "schema_migration"),
    ("raw", "ingested_asset"),
    ("raw", "data_quality_issue"),
    ("core", "game"),
    ("core", "player"),
    ("core", "player_name"),
    ("core", "batting_box"),
    ("core", "pitching_box"),
    ("core", "plate_appearance"),
    ("core", "pitch"),
    ("core", "pa_event"),
    ("core", "runner"),
}


def test_migrate_creates_schemas(db):
    with db.cursor() as cur:
        cur.execute(
            """
            SELECT schema_name
            FROM information_schema.schemata
            WHERE schema_name = ANY(%s)
            """,
            (list(EXPECTED_SCHEMAS),),
        )
        schemas = {row[0] for row in cur.fetchall()}

        cur.execute(
            """
            SELECT table_schema, table_name
            FROM information_schema.tables
            WHERE table_schema = ANY(%s)
              AND table_type = 'BASE TABLE'
            """,
            (list(EXPECTED_SCHEMAS),),
        )
        tables = {(row[0], row[1]) for row in cur.fetchall()}

    assert schemas == EXPECTED_SCHEMAS
    assert EXPECTED_TABLES.issubset(tables)


def test_migrate_is_idempotent(db):
    applied = migrate(db)
    assert applied == []


def test_foreign_key_columns_used_by_cascade_deletes_are_indexed(db):
    # Replacing a game deletes core.game and cascades; without an index on the
    # child FK column every delete scans the whole child table (3.5 s per game).
    wanted = {
        ("plate_appearance", "game_id"),
        ("pa_event", "pa_id"),
        ("pitch", "pa_id"),
        ("runner", "pa_id"),
        ("player_name", "first_seen_game_id"),
        ("game", "source_asset_id"),
        ("data_quality_issue", "asset_id"),
    }
    with db.cursor() as cur:
        cur.execute(
            """
            SELECT c.relname, a.attname
            FROM pg_index i
            JOIN pg_class c ON c.oid = i.indrelid
            JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = i.indkey[0]
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname IN ('core', 'raw')
            """
        )
        leading = {(r[0], r[1]) for r in cur.fetchall()}
    assert wanted <= leading
