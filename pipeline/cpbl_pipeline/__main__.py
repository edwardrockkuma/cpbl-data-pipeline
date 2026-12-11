"""Command line entry point: `python -m cpbl_pipeline sync`."""

import os
from pathlib import Path
import sys
import tempfile
import time

from cpbl_pipeline.db import connect, migrate
from cpbl_pipeline.releases import github_client
from cpbl_pipeline.sync import sync

DEFAULT_DATABASE_URL = "postgresql://cpbl:cpbl@localhost:5434/cpbl"


def main(argv: list[str]) -> int:
    if argv != ["sync"]:
        print("usage: python -m cpbl_pipeline sync", file=sys.stderr)
        return 2
    started = time.monotonic()
    conn = connect(os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL))
    try:
        migrate(conn)
        with tempfile.TemporaryDirectory(prefix="cpbl-sync-") as tmp, github_client() as client:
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
