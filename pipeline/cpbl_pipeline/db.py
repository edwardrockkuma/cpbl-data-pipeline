"""Database connection and SQL migration runner."""

import os
from pathlib import Path

import psycopg


def _default_migrations_dir() -> Path:
    env_dir = os.environ.get("CPBL_MIGRATIONS_DIR")
    if env_dir:
        return Path(env_dir)
    return Path(__file__).resolve().parents[2] / "db" / "migrations"


def connect(dsn: str) -> psycopg.Connection:
    """Open a psycopg connection to PostgreSQL."""
    return psycopg.connect(dsn)


def migrate(
    conn: psycopg.Connection, migrations_dir: Path | None = None
) -> list[str]:
    """Apply pending SQL migrations in filename order and return applied filenames."""
    target_dir = migrations_dir or _default_migrations_dir()
    sql_files = sorted(target_dir.glob("*.sql"), key=lambda p: p.name)

    with conn.cursor() as cur:
        cur.execute("CREATE SCHEMA IF NOT EXISTS raw;")
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS raw.schema_migration (
                filename text PRIMARY KEY,
                applied_at timestamptz NOT NULL DEFAULT now()
            );
            """
        )
        cur.execute("SELECT filename FROM raw.schema_migration;")
        already_applied = {row[0] for row in cur.fetchall()}

    applied: list[str] = []
    for sql_file in sql_files:
        if sql_file.name in already_applied:
            continue
        sql = sql_file.read_text(encoding="utf-8")
        with conn.cursor() as cur:
            cur.execute(sql)
            cur.execute(
                "INSERT INTO raw.schema_migration (filename) VALUES (%s);",
                (sql_file.name,),
            )
        applied.append(sql_file.name)

    conn.commit()
    return applied
