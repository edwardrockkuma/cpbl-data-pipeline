"""Download release zip assets and iterate per-game JSON files from memory."""

from collections.abc import Iterator
import hashlib
import logging
from pathlib import Path, PurePosixPath
import re
import zipfile

import httpx

from cpbl_pipeline.releases import ReleaseAsset

logger = logging.getLogger(__name__)

_GAME_FILE_RE = re.compile(r"-G\d+\.json$")
MAX_MEMBER_BYTES = 50 * 1024 * 1024


def download_asset(
    client: httpx.Client, asset: ReleaseAsset, dest_dir: Path
) -> tuple[Path, str]:
    """Stream a release zip asset to dest_dir while computing its SHA-256 hex digest."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / asset.asset_name
    digest = hashlib.sha256()

    with client.stream("GET", asset.download_url) as response:
        response.raise_for_status()
        with dest_path.open("wb") as fp:
            for chunk in response.iter_bytes():
                fp.write(chunk)
                digest.update(chunk)

    return dest_path, digest.hexdigest()


def iter_game_files(zip_path: Path) -> Iterator[tuple[str, bytes]]:
    """Yield (filename, content) for each per-game JSON member inside a zip archive."""
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            basename = PurePosixPath(info.filename).name
            if not _GAME_FILE_RE.search(basename):
                continue
            if info.file_size > MAX_MEMBER_BYTES:
                logger.warning(
                    "Skipping oversized zip member %s (%d bytes > %d)",
                    info.filename,
                    info.file_size,
                    MAX_MEMBER_BYTES,
                )
                continue
            yield basename, zf.read(info)
