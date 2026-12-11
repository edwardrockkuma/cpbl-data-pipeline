from datetime import UTC, datetime
import json
from pathlib import Path

import httpx

from cpbl_pipeline.releases import ReleaseAsset, list_release_assets, parse_asset_name

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "releases.json"


def test_parse_asset_name_regular_zip() -> None:
    assert parse_asset_name("CPBL-2023-G1-G150-OpenData.zip") == (2023, "regular")


def test_parse_asset_name_challenge_taiwan_series_and_ignored() -> None:
    assert parse_asset_name("CPBL-2025-Challenge-OpenData.zip") == (2025, "challenge")
    assert parse_asset_name("CPBL-2024-TaiwanSeries-OpenData.zip") == (
        2024,
        "taiwan_series",
    )
    assert parse_asset_name("CPBL-2024-OpenData.rar") is None
    assert parse_asset_name("README.md") is None


def test_list_release_assets_sorted_and_zip_only() -> None:
    payload = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/repos/rebas-tw/rebas.tw-open-data/releases"
        return httpx.Response(200, json=payload)

    client = httpx.Client(
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
    )
    assets = list_release_assets(client)

    assert [a.asset_name for a in assets] == [
        "CPBL-2023-G1-G150-OpenData.zip",
        "CPBL-2023-G1-G300-OpenData.zip",
        "CPBL-2026-G1-G30-OpenData.zip",
        "CPBL-2025-Challenge-OpenData.zip",
    ]
    assert all(isinstance(a, ReleaseAsset) for a in assets)
    assert assets[0] == ReleaseAsset(
        release_tag="v0.1.0-2023",
        asset_name="CPBL-2023-G1-G150-OpenData.zip",
        published_at=datetime(2023, 6, 1, 12, 0, tzinfo=UTC),
        download_url="https://example.invalid/v0.1.0-2023/CPBL-2023-G1-G150-OpenData.zip",
        size=150000,
        updated_at=datetime(2023, 6, 1, 12, 5, tzinfo=UTC),
        season=2023,
        kind="regular",
    )
    assert assets[3].release_tag == "v0.1.1-2026"
    assert assets[3].season == 2025
    assert assets[3].kind == "challenge"


def test_list_release_assets_follows_pagination() -> None:
    page1 = [
        {
            "tag_name": "v0.1.0-2025",
            "published_at": "2025-05-01T10:00:00Z",
            "assets": [
                {
                    "name": "CPBL-2025-G1-G50-OpenData.zip",
                    "browser_download_url": "https://example.invalid/2025.zip",
                    "size": 1000,
                    "updated_at": "2025-05-01T10:00:00Z",
                }
            ],
        }
    ]
    page2 = [
        {
            "tag_name": "v0.1.0-2024",
            "published_at": "2024-05-01T10:00:00Z",
            "assets": [
                {
                    "name": "CPBL-2024-TaiwanSeries-OpenData.zip",
                    "browser_download_url": "https://example.invalid/2024-ts.zip",
                    "size": 2000,
                    "updated_at": "2024-05-01T10:00:00Z",
                }
            ],
        }
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("page") == "2":
            return httpx.Response(200, json=page2)
        return httpx.Response(
            200,
            json=page1,
            headers={
                "Link": (
                    '<https://api.github.com/repos/rebas-tw/rebas.tw-open-data/releases?page=2>; rel="next", '
                    '<https://api.github.com/repos/rebas-tw/rebas.tw-open-data/releases?page=2>; rel="last"'
                )
            },
        )

    client = httpx.Client(
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
    )
    assets = list_release_assets(client)

    assert [a.asset_name for a in assets] == [
        "CPBL-2024-TaiwanSeries-OpenData.zip",
        "CPBL-2025-G1-G50-OpenData.zip",
    ]
