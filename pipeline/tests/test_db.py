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
