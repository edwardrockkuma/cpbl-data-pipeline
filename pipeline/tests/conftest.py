import os
import pytest

from cpbl_pipeline.db import connect, migrate

DEFAULT_TEST_DATABASE_URL = "postgresql://cpbl:cpbl@localhost:5434/cpbl_test"


@pytest.fixture
def db():
    dsn = os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_DATABASE_URL)
    conn = connect(dsn)
    try:
        with conn.cursor() as cur:
            cur.execute("DROP SCHEMA IF EXISTS raw, core, stats CASCADE;")
        conn.commit()
        migrate(conn)
        yield conn
    finally:
        conn.close()
