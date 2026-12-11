"""Command line entry point: `python -m cpbl_pipeline sync`."""

import os
from pathlib import Path
import sys
import tempfile
import time

import httpx

from cpbl_pipeline.db import connect, migrate
from cpbl_pipeline.sync import sync

DEFAULT_DATABASE_URL = "postgresql://cpbl:cpbl@localhost:5434/cpbl"
_TRUSTED_HOSTS = ("api.github.com", "github.com")


def _client() -> httpx.Client:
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


def main(argv: list[str]) -> int:
    if argv != ["sync"]:
        print("usage: python -m cpbl_pipeline sync", file=sys.stderr)
        return 2
    started = time.monotonic()
    conn = connect(os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL))
    try:
        migrate(conn)
        with tempfile.TemporaryDirectory(prefix="cpbl-sync-") as tmp, _client() as client:
            reports = sync(conn, client, Path(tmp))
    finally:
        conn.close()
    for r in reports:
        state = "unchanged" if r.unchanged else (
            f"inserted={r.inserted} replaced={r.replaced} skipped={r.skipped}"
            f" rejected={r.rejected} issues={r.issues}"
        )
        print(f"{r.release_tag} {r.asset_name}: {state}")
    print(f"{len(reports)} asset(s) synced in {time.monotonic() - started:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
