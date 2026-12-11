"""Daily sync of Rebas Open Data release assets into PostgreSQL.

The DAG only orchestrates: every step calls into `cpbl_pipeline`, which does
not import Airflow. XCom carries plain JSON dicts (assets and reports), never
dataclasses, so any XCom backend can serialise them.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
import logging
from pathlib import Path
import tempfile
from urllib.parse import quote

from airflow.sdk import Connection, dag, task

from cpbl_pipeline.db import connect, migrate
from cpbl_pipeline.releases import (
    asset_from_dict,
    asset_to_dict,
    github_client,
    list_release_assets,
)
from cpbl_pipeline.stats.refresh import refresh_stats as refresh_all_stats
from cpbl_pipeline.sync import ingest_asset as ingest_one_asset
from cpbl_pipeline.sync import pending_assets

CPBL_DB_CONN_ID = "cpbl_db"
log = logging.getLogger(__name__)


def _cpbl_dsn() -> str:
    """Build a libpq URI from the Airflow connection.

    Airflow normalises the `postgresql` scheme to conn_type `postgres`, so we
    rebuild the URI from its fields instead of trusting get_uri().
    """
    c = Connection.get(CPBL_DB_CONN_ID)
    auth = quote(c.login or "", safe="")
    if c.password:
        auth += ":" + quote(c.password, safe="")
    return f"postgresql://{auth}@{c.host}:{c.port or 5432}/{c.schema}"


def _by_published_at(assets: list[dict]) -> list[dict]:
    # ISO 8601 strings with the same offset sort chronologically, but parse to
    # be safe against mixed offsets.
    return sorted(assets, key=lambda a: datetime.fromisoformat(a["published_at"]))


@dag(
    dag_id="rebas_release_sync",
    schedule="@daily",
    start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,
    tags=["cpbl"],
)
def rebas_release_sync():
    @task
    def list_releases() -> list[dict]:
        with github_client() as client:
            assets = list_release_assets(client)
        return _by_published_at([asset_to_dict(a) for a in assets])

    @task.short_circuit
    def diff_against_ingested(assets: list[dict]) -> list[dict]:
        """Pending assets, oldest first; an empty list skips everything downstream."""
        conn = connect(_cpbl_dsn())
        try:
            migrate(conn)  # idempotent; keeps the schema current before the diff
            pending = pending_assets(conn, [asset_from_dict(a) for a in assets])
        finally:
            conn.close()
        log.info("%d of %d asset(s) pending", len(pending), len(assets))
        return _by_published_at([asset_to_dict(a) for a in pending])

    # Same game can be in two assets; process strictly one at a time in
    # published_at order so the newer release is the last writer.
    @task(max_active_tis_per_dag=1)
    def ingest_asset(asset: dict) -> dict:
        conn = connect(_cpbl_dsn())
        try:
            with tempfile.TemporaryDirectory(prefix="cpbl-sync-") as tmp, github_client() as client:
                report = ingest_one_asset(conn, client, asset_from_dict(asset), Path(tmp))
        finally:
            conn.close()
        return asdict(report)

    @task
    def refresh_stats(reports: list[dict]) -> None:
        """Rebuild every season's stats tables.

        All seasons, not just those of the ingested assets: the asset reports
        do not carry seasons, a full rebuild of all seasons takes seconds,
        and a formula change reaches every season on the next run that has
        new data. Skipped with everything else when no asset is pending
        (D12 short-circuit).
        """
        log.info("refreshing stats after %d asset report(s)", len(list(reports)))
        conn = connect(_cpbl_dsn())
        try:
            refresh_all_stats(conn)
        finally:
            conn.close()

    pending = diff_against_ingested(list_releases())
    refresh_stats(ingest_asset.expand(asset=pending))


rebas_release_sync()
