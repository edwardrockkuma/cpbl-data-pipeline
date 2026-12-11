"""Discover and classify CPBL Open Data release assets from GitHub."""

from dataclasses import asdict, dataclass
from datetime import datetime
import os
import re

import httpx

from cpbl_pipeline.constants import UPSTREAM_REPO

_ASSET_NAME_RE = re.compile(r"^CPBL-(\d{4})-.*\.zip$")
_TRUSTED_HOSTS = ("api.github.com", "github.com")
_DATETIME_FIELDS = ("published_at", "updated_at")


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


def asset_to_dict(asset: ReleaseAsset) -> dict:
    """JSON-safe form of an asset (datetimes as ISO 8601), e.g. for Airflow XCom."""
    data = asdict(asset)
    for field in _DATETIME_FIELDS:
        data[field] = data[field].isoformat()
    return data


def asset_from_dict(data: dict) -> ReleaseAsset:
    """Inverse of asset_to_dict."""
    values = dict(data)
    for field in _DATETIME_FIELDS:
        values[field] = datetime.fromisoformat(values[field])
    return ReleaseAsset(**values)


def github_client() -> httpx.Client:
    """GitHub client; the token (if any) is only ever sent to GitHub hosts."""
    token = os.environ.get("GITHUB_TOKEN")

    def add_auth(request: httpx.Request) -> None:
        host = request.url.host
        if token and (host in _TRUSTED_HOSTS or host.endswith(".github.com")):
            request.headers["Authorization"] = f"Bearer {token}"

    return httpx.Client(
        base_url="https://api.github.com",
        headers={"Accept": "application/vnd.github+json"},
        timeout=httpx.Timeout(60.0),
        follow_redirects=True,
        event_hooks={"request": [add_auth]},
    )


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
