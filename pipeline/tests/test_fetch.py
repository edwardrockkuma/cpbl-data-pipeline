from datetime import UTC, datetime
import hashlib
import logging
from pathlib import Path
import zipfile

import httpx
import pytest

from cpbl_pipeline.fetch import download_asset, iter_game_files
from cpbl_pipeline.releases import ReleaseAsset


def test_iter_game_files_skips_aggregate(tmp_path: Path) -> None:
    zip_path = tmp_path / "CPBL-2026.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("CPBL-2026-G1.json", b'{"game": 1}')
        zf.writestr("CPBL-2026-G2.json", b'{"game": 2}')
        zf.writestr("CPBL-2026-OpenData.json", b'{"all": true}')
        zf.writestr("readme.txt", b"hello")

    result = list(iter_game_files(zip_path))

    assert result == [
        ("CPBL-2026-G1.json", b'{"game": 1}'),
        ("CPBL-2026-G2.json", b'{"game": 2}'),
    ]


def test_iter_game_files_handles_folder_prefix(tmp_path: Path) -> None:
    zip_path = tmp_path / "CPBL-2025.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("CPBL-2025/CPBL-2025-G7.json", b'{"game": 7}')
        zf.writestr("CPBL-2025/CPBL-2025-OpenData.json", b'{"all": true}')

    result = list(iter_game_files(zip_path))

    assert result == [("CPBL-2025-G7.json", b'{"game": 7}')]


def test_iter_game_files_handles_chinese_names(tmp_path: Path) -> None:
    zip_path = tmp_path / "CPBL-2025-zh.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("中職2025年-G343.json", b'{"game": 343}')
        zf.writestr("中職2025年-OpenData.json", b'{"all": true}')

    result = list(iter_game_files(zip_path))

    assert result == [("中職2025年-G343.json", b'{"game": 343}')]


def test_iter_game_files_skips_oversized_member(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    zip_path = tmp_path / "CPBL-bomb.zip"
    oversized = b"0" * (50 * 1024 * 1024 + 1)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("CPBL-2025-G1.json", oversized)
        zf.writestr("CPBL-2025-G2.json", b'{"game": 2}')

    with caplog.at_level(logging.WARNING):
        result = list(iter_game_files(zip_path))

    assert result == [("CPBL-2025-G2.json", b'{"game": 2}')]
    assert "CPBL-2025-G1.json" in caplog.text


def test_download_asset_hashes_content(tmp_path: Path) -> None:
    payload = b"PK\x03\x04dummy-zip-stream-payload" * 100
    expected_sha = hashlib.sha256(payload).hexdigest()
    asset = ReleaseAsset(
        release_tag="v0.1.0-2026",
        asset_name="CPBL-2026-G1-G30-OpenData.zip",
        published_at=datetime(2026, 4, 1, 12, 0, tzinfo=UTC),
        download_url="https://example.invalid/CPBL-2026-G1-G30-OpenData.zip",
        size=len(payload),
        updated_at=datetime(2026, 4, 1, 12, 0, tzinfo=UTC),
        season=2026,
        kind="regular",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == asset.download_url
        return httpx.Response(200, content=payload)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    dest_dir = tmp_path / "downloads"

    zip_path, sha256_hex = download_asset(client, asset, dest_dir)

    assert zip_path == dest_dir / "CPBL-2026-G1-G30-OpenData.zip"
    assert zip_path.read_bytes() == payload
    assert sha256_hex == expected_sha
