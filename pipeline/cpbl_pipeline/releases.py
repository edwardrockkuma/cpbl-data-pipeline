"""Discover and classify CPBL Open Data release assets from GitHub."""

from dataclasses import dataclass
from datetime import datetime
import re

import httpx

from cpbl_pipeline.constants import UPSTREAM_REPO

_ASSET_NAME_RE = re.compile(r"^CPBL-(\d{4})-.*\.zip$")


@dataclass(frozen=True)
class ReleaseAsset:
    release_tag: str
    asset_name: str
    published_at: datetime
    download_url: str
    size: int
    updated_at: datetime
    season: int
    kind: str  # regular | challenge | taiwan_series


def parse_asset_name(name: str) -> tuple[int, str] | None:
    """Parse season year and series kind from a release asset filename."""
    match = _ASSET_NAME_RE.match(name)
    if match is None:
        return None
    season = int(match.group(1))
    if "Challenge" in name:
        kind = "challenge"
    elif "TaiwanSeries" in name:
        kind = "taiwan_series"
    else:
        kind = "regular"
    return season, kind


def list_release_assets(client: httpx.Client) -> list[ReleaseAsset]:
    """Fetch releases from GitHub API and return parsed zip assets sorted oldest-first."""
    assets: list[ReleaseAsset] = []
    next_url: str | None = f"/repos/{UPSTREAM_REPO}/releases"

    while next_url is not None:
        response = client.get(next_url)
        response.raise_for_status()

        for release in response.json():
            published_at = datetime.fromisoformat(release["published_at"])
            tag = release["tag_name"]
            for raw_asset in release["assets"]:
                parsed = parse_asset_name(raw_asset["name"])
                if parsed is None:
                    continue
                season, kind = parsed
                assets.append(
                    ReleaseAsset(
                        release_tag=tag,
                        asset_name=raw_asset["name"],
                        published_at=published_at,
                        download_url=raw_asset["browser_download_url"],
                        size=raw_asset["size"],
                        updated_at=datetime.fromisoformat(raw_asset["updated_at"]),
                        season=season,
                        kind=kind,
                    )
                )

        next_link = response.links.get("next")
        next_url = next_link["url"] if next_link is not None else None

    assets.sort(key=lambda a: a.published_at)
    return assets
