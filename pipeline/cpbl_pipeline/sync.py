"""Sync release assets into the database, one asset and one game at a time."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path

import httpx
import psycopg

from cpbl_pipeline.fetch import download_asset, iter_game_files
from cpbl_pipeline.load import load_game, record_issues, replace_game_issues
from cpbl_pipeline.model import Issue, StructuralError
from cpbl_pipeline.parse import parse_game
from cpbl_pipeline.players import resolve_player_ids
from cpbl_pipeline.reconcile import reconcile
from cpbl_pipeline.releases import ReleaseAsset, list_release_assets


@dataclass
class AssetReport:
    release_tag: str
    asset_name: str
    sha256: str
    inserted: int
    replaced: int
    skipped: int
    rejected: int
    issues: int
    unchanged: bool


def pending_assets(
    conn: psycopg.Connection, assets: list[ReleaseAsset]
) -> list[ReleaseAsset]:
    """Assets never completed, or changed upstream since they were ingested."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT release_tag, asset_name, ingested_at, completed_at"
            " FROM raw.ingested_asset"
        )
        known = {(r[0], r[1]): (r[2], r[3]) for r in cur.fetchall()}
    conn.commit()  # end the read transaction: later writers need an idle connection

    pending = []
    for asset in assets:
        row = known.get((asset.release_tag, asset.asset_name))
        if row is None:
            pending.append(asset)
            continue
        ingested_at, completed_at = row
        if completed_at is None or asset.updated_at > ingested_at:
            pending.append(asset)
    return pending


def _begin_asset(
    conn: psycopg.Connection, asset: ReleaseAsset
) -> tuple[int, str | None]:
    """Create (or reuse) the asset row, mark it uncompleted, and commit.

    Games and issues reference this row by FK and are committed one by one, so
    the row has to be durable before the first game is loaded. Returns the row
    id and the sha256 of the last completed ingestion (None if there was none,
    including when the previous attempt crashed).
    """
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, sha256, completed_at FROM raw.ingested_asset"
            " WHERE release_tag = %s AND asset_name = %s FOR UPDATE",
            (asset.release_tag, asset.asset_name),
        )
        row = cur.fetchone()
        if row is None:
            cur.execute(
                "INSERT INTO raw.ingested_asset (release_tag, asset_name,"
                " published_at, sha256, game_count, rejected_count, issue_count)"
                " VALUES (%s, %s, %s, '', 0, 0, 0) RETURNING id",
                (asset.release_tag, asset.asset_name, asset.published_at),
            )
            asset_id, previous_sha = cur.fetchone()[0], None
        else:
            asset_id = row[0]
            previous_sha = row[1] if row[2] is not None else None
            cur.execute(
                "UPDATE raw.ingested_asset SET completed_at = NULL,"
                " published_at = %s WHERE id = %s",
                (asset.published_at, asset_id),
            )
    conn.commit()
    return asset_id, previous_sha


def ingest_asset(
    conn: psycopg.Connection,
    client: httpx.Client,
    asset: ReleaseAsset,
    workdir: Path,
) -> AssetReport:
    """Download one asset and load each of its games."""
    asset_id, previous_sha = _begin_asset(conn, asset)
    zip_path, sha256 = download_asset(client, asset, workdir)
    if sha256 == previous_sha:
        # Same bytes as the last completed run: nothing to reload. Restore the
        # completed mark and bump ingested_at so the asset stops being pending.
        zip_path.unlink(missing_ok=True)
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE raw.ingested_asset SET ingested_at = now(),"
                " completed_at = now() WHERE id = %s",
                (asset_id,),
            )
        conn.commit()
        return AssetReport(
            asset.release_tag, asset.asset_name, sha256, 0, 0, 0, 0, 0, True
        )
    # Reprocessing starts from a clean slate, otherwise a retry would add every
    # asset-level issue (e.g. structural_error, which has no game key) again.
    with conn.cursor() as cur:
        cur.execute("DELETE FROM raw.data_quality_issue WHERE asset_id = %s", (asset_id,))
    conn.commit()
    inserted = replaced = skipped = rejected = issue_count = 0
    try:
        for name, raw_bytes in iter_game_files(zip_path):
            key = None
            try:
                try:
                    raw = json.loads(raw_bytes)
                    if not isinstance(raw, dict):
                        raise StructuralError("game file is not a JSON object")
                    game, issues = parse_game(raw, asset.kind)
                except (json.JSONDecodeError, UnicodeDecodeError, StructuralError) as exc:
                    record_issues(conn, asset_id, None, [Issue(
                        "error", "structural_error",
                        {"file": name, "message": str(exc) or type(exc).__name__},
                    )])
                    rejected += 1
                    issue_count += 1
                    continue
                key = (game.season, game.kind, game.seq)
                ids, id_issues = resolve_player_ids(game)
                issues = [*issues, *id_issues, *reconcile(game, ids)]
                result = load_game(conn, game, ids, asset_id, asset.published_at)
                if result != "skipped_newer_exists":
                    # Warnings describe the loaded version; a skipped copy's
                    # warnings would describe data that is not in core.
                    replace_game_issues(conn, asset_id, key, issues)
                    issue_count += len(issues)
            except Exception as exc:
                # One bad game must not block the asset (and every later run of
                # it). Undo whatever the failed step left open, record why, go on.
                conn.rollback()
                record_issues(conn, asset_id, key, [Issue(
                    "error", "load_error",
                    {"file": name, "error_class": type(exc).__name__, "message": str(exc)},
                )])
                rejected += 1
                issue_count += 1
                continue
            if result == "inserted":
                inserted += 1
            elif result == "replaced":
                replaced += 1
            else:
                skipped += 1
    finally:
        zip_path.unlink(missing_ok=True)

    with conn.cursor() as cur:
        cur.execute(
            "UPDATE raw.ingested_asset SET sha256 = %s, game_count = %s,"
            " rejected_count = %s, issue_count = %s,"
            " ingested_at = now(), completed_at = now() WHERE id = %s",
            (sha256, inserted + replaced + skipped, rejected, issue_count, asset_id),
        )
    conn.commit()
    return AssetReport(
        asset.release_tag, asset.asset_name, sha256,
        inserted, replaced, skipped, rejected, issue_count, False,
    )


def sync(
    conn: psycopg.Connection, client: httpx.Client, workdir: Path
) -> list[AssetReport]:
    """Ingest every pending asset, oldest release first."""
    assets = list_release_assets(client)
    pending = pending_assets(conn, assets)
    pending.sort(key=lambda a: a.published_at)
    return [ingest_asset(conn, client, a, workdir) for a in pending]
