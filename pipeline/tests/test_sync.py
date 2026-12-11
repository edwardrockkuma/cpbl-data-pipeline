"""End-to-end sync tests: fake GitHub (MockTransport) serving hand-made zips."""

from __future__ import annotations

import copy
import io
import json
import zipfile
from pathlib import Path

import httpx

from cpbl_pipeline.sync import pending_assets, sync
from cpbl_pipeline.releases import list_release_assets

FIXTURE = Path(__file__).parent / "fixtures" / "game_small.json"


def _game(season: int, seq: int) -> dict:
    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
    raw = copy.deepcopy(raw)
    raw["season"] = season
    raw["seasonId"] = f"CPBL-{season}-JO"
    raw["seq"] = seq
    return raw


def _zip(games: list[dict] | list[tuple[str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for g in games:
            if isinstance(g, tuple):
                zf.writestr(*g)
            else:
                zf.writestr(f"CPBL-{g['season']}-G{g['seq']}.json", json.dumps(g))
        zf.writestr("CPBL-x-OpenData.json", b"{}")
    return buf.getvalue()


class FakeGithub:
    """releases: list of (tag, published_at, [(asset_name, zip_bytes)])."""

    def __init__(self) -> None:
        self.releases: list[tuple[str, str, list[tuple[str, bytes]]]] = []
        self.downloads = 0
        self.updated: dict[str, str] = {}  # asset_name -> updated_at override

    def client(self) -> httpx.Client:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/releases"):
                return httpx.Response(200, json=[
                    {
                        "tag_name": tag,
                        "published_at": published,
                        "assets": [
                            {
                                "name": name,
                                "browser_download_url": f"https://dl.invalid/{tag}/{name}",
                                "size": len(data),
                                "updated_at": self.updated.get(name, published),
                            }
                            for name, data in assets
                        ],
                    }
                    for tag, published, assets in self.releases
                ])
            self.downloads += 1
            _, tag, name = request.url.path.split("/")
            for t, _, assets in self.releases:
                for n, data in assets:
                    if (t, n) == (tag, name):
                        return httpx.Response(200, content=data)
            return httpx.Response(404)

        return httpx.Client(
            base_url="https://api.github.com", transport=httpx.MockTransport(handler)
        )


def test_split_season_assets_both_kept(db, tmp_path: Path) -> None:
    gh = FakeGithub()
    gh.releases = [(
        "v0.1.0-2023",
        "2023-06-01T12:00:00Z",
        [
            ("CPBL-2023-G1-G150-OpenData.zip", _zip([_game(2023, 1), _game(2023, 2)])),
            ("CPBL-2023-G151-G300-OpenData.zip", _zip([_game(2023, 151), _game(2023, 152)])),
        ],
    )]

    reports = sync(db, gh.client(), tmp_path)

    assert [r.inserted for r in reports] == [2, 2]
    with db.cursor() as cur:
        cur.execute("SELECT seq FROM core.game WHERE season = 2023 ORDER BY seq")
        assert [r[0] for r in cur.fetchall()] == [1, 2, 151, 152]


def test_second_sync_is_noop(db, tmp_path: Path) -> None:
    gh = FakeGithub()
    gh.releases = [(
        "v0.1.1-2026",
        "2026-11-01T00:00:00Z",
        [("CPBL-2026-G1-G2-OpenData.zip", _zip([_game(2026, 1), _game(2026, 2)]))],
    )]
    client = gh.client()
    assert len(sync(db, client, tmp_path)) == 1
    downloads = gh.downloads

    assert pending_assets(db, list_release_assets(client)) == []
    assert sync(db, client, tmp_path) == []
    assert gh.downloads == downloads


def test_structural_error_rejects_only_that_game(db, tmp_path: Path) -> None:
    broken = _game(2026, 2)
    del broken["awayBatterBox"]  # required list missing -> StructuralError
    gh = FakeGithub()
    gh.releases = [(
        "v0.1.1-2026",
        "2026-11-01T00:00:00Z",
        [(
            "CPBL-2026-G1-G4-OpenData.zip",
            _zip([
                _game(2026, 1),
                broken,
                ("CPBL-2026-G3.json", b"{not json"),
                ("CPBL-2026-G4.json", b"\xff\xfe\x00"),
                _game(2026, 5),
            ]),
        )],
    )]

    (report,) = sync(db, gh.client(), tmp_path)

    assert (report.inserted, report.rejected) == (2, 3)
    with db.cursor() as cur:
        cur.execute("SELECT seq FROM core.game ORDER BY seq")
        assert [r[0] for r in cur.fetchall()] == [1, 5]
        cur.execute(
            "SELECT severity, issue_type, season, seq, detail->>'file'"
            " FROM raw.data_quality_issue WHERE issue_type = 'structural_error'"
            " ORDER BY detail->>'file'"
        )
        rows = cur.fetchall()
    assert [(r[0], r[4]) for r in rows] == [
        ("error", "CPBL-2026-G2.json"),
        ("error", "CPBL-2026-G3.json"),
        ("error", "CPBL-2026-G4.json"),
    ]
    assert report.issues >= 3


def _snapshot(conn) -> dict:
    out = {}
    with conn.cursor() as cur:
        for table in (
            "core.game", "core.batting_box", "core.pitching_box",
            "core.plate_appearance", "core.pitch", "core.player",
        ):
            cur.execute(f"SELECT count(*) FROM {table}")
            out[table] = cur.fetchone()[0]
        cur.execute(
            "SELECT g.season, g.kind, g.seq, a.release_tag, a.asset_name"
            " FROM core.game g JOIN raw.ingested_asset a ON a.id = g.source_asset_id"
            " ORDER BY 1, 2, 3"
        )
        out["sources"] = cur.fetchall()
    conn.commit()
    return out


def test_full_and_incremental_load_equal(db, tmp_path: Path) -> None:
    first = ("CPBL-2026-G1-G2-OpenData.zip", _zip([_game(2026, 1), _game(2026, 2)]))
    second = ("CPBL-2026-G3-G4-OpenData.zip", _zip([_game(2026, 3), _game(2026, 4)]))
    gh = FakeGithub()

    gh.releases = [("v1", "2026-10-01T00:00:00Z", [first])]
    sync(db, gh.client(), tmp_path)
    gh.releases.append(("v2", "2026-11-01T00:00:00Z", [second]))
    sync(db, gh.client(), tmp_path)
    incremental = _snapshot(db)

    with db.cursor() as cur:
        cur.execute(
            "TRUNCATE raw.data_quality_issue, raw.ingested_asset, core.game,"
            " core.player CASCADE"
        )
    db.commit()
    sync(db, gh.client(), tmp_path)
    full = _snapshot(db)

    assert full == incremental
    assert full["core.game"] == 4
    assert [s[3] for s in full["sources"]] == ["v1", "v1", "v2", "v2"]


def test_touched_asset_with_same_content_is_unchanged(db, tmp_path: Path) -> None:
    gh = FakeGithub()
    name = "CPBL-2026-G1-G2-OpenData.zip"
    gh.releases = [(
        "v1", "2026-10-01T00:00:00Z", [(name, _zip([_game(2026, 1), _game(2026, 2)]))]
    )]
    (first,) = sync(db, gh.client(), tmp_path)
    assert first.unchanged is False

    with db.cursor() as cur:  # pretend the first ingest happened back in October
        cur.execute("UPDATE raw.ingested_asset SET ingested_at = '2026-10-02'")
    db.commit()
    gh.updated[name] = "2026-11-01T00:00:00Z"  # re-uploaded, same bytes
    assert len(pending_assets(db, list_release_assets(gh.client()))) == 1
    (second,) = sync(db, gh.client(), tmp_path)

    assert second.unchanged is True
    assert second.sha256 == first.sha256
    assert (second.inserted, second.replaced, second.skipped) == (0, 0, 0)
    assert sync(db, gh.client(), tmp_path) == []  # stamped, no longer pending


def test_changed_asset_replaces_its_games(db, tmp_path: Path) -> None:
    gh = FakeGithub()
    name = "CPBL-2026-G1-G2-OpenData.zip"
    gh.releases = [("v1", "2026-10-01T00:00:00Z", [(name, _zip([_game(2026, 1)]))])]
    sync(db, gh.client(), tmp_path)

    gh.releases = [(
        "v1", "2026-10-01T00:00:00Z", [(name, _zip([_game(2026, 1), _game(2026, 2)]))]
    )]
    with db.cursor() as cur:
        cur.execute("UPDATE raw.ingested_asset SET ingested_at = '2026-10-02'")
    db.commit()
    gh.updated[name] = "2026-11-01T00:00:00Z"
    (report,) = sync(db, gh.client(), tmp_path)

    assert (report.unchanged, report.inserted, report.replaced) == (False, 1, 1)


def test_crashed_asset_is_retried(db, tmp_path: Path) -> None:
    gh = FakeGithub()
    name = "CPBL-2026-G1-G2-OpenData.zip"
    gh.releases = [(
        "v1", "2026-10-01T00:00:00Z", [(name, _zip([_game(2026, 1), _game(2026, 2)]))]
    )]
    sync(db, gh.client(), tmp_path)
    with db.cursor() as cur:  # simulate a crash before the final stamp
        cur.execute("UPDATE raw.ingested_asset SET completed_at = NULL")
    db.commit()

    assert len(pending_assets(db, list_release_assets(gh.client()))) == 1
    (report,) = sync(db, gh.client(), tmp_path)
    assert report.unchanged is False  # never completed, so nothing to compare to
    assert report.replaced == 2


def test_unknown_result_code_is_recorded_not_fatal(db, tmp_path: Path) -> None:
    odd = _game(2026, 1)
    odd["awayPAList"][0]["result"] = "ZZ_NEW"
    gh = FakeGithub()
    gh.releases = [(
        "v1", "2026-10-01T00:00:00Z", [("CPBL-2026-G1-OpenData.zip", _zip([odd]))]
    )]

    (report,) = sync(db, gh.client(), tmp_path)

    assert (report.inserted, report.rejected) == (1, 0)
    with db.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM raw.data_quality_issue"
            " WHERE detail::text LIKE '%ZZ_NEW%' AND seq = 1"
        )
        assert cur.fetchone()[0] >= 1


def _count_issues(conn, where: str) -> int:
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) FROM raw.data_quality_issue WHERE {where}")
        n = cur.fetchone()[0]
    conn.commit()
    return n


def test_retried_asset_keeps_one_structural_error(db, tmp_path: Path) -> None:
    gh = FakeGithub()
    name = "CPBL-2026-G1-G2-OpenData.zip"
    gh.releases = [(
        "v1", "2026-10-01T00:00:00Z",
        [(name, _zip([_game(2026, 1), ("CPBL-2026-G2.json", b"{not json")]))],
    )]
    sync(db, gh.client(), tmp_path)
    with db.cursor() as cur:  # crash before the final stamp
        cur.execute("UPDATE raw.ingested_asset SET completed_at = NULL")
    db.commit()

    (report,) = sync(db, gh.client(), tmp_path)

    assert _count_issues(db, "issue_type = 'structural_error'") == 1
    assert report.rejected == 1


def test_unexpected_error_in_one_game_rejects_only_that_game(
    db, tmp_path: Path, monkeypatch
) -> None:
    import cpbl_pipeline.sync as sync_module

    real_load = sync_module.load_game
    calls = {"n": 0}

    def flaky(conn, game, ids, asset_id, published_at):
        calls["n"] += 1
        if game.seq == 2:
            conn.execute("SELECT 1")  # leave a transaction open, like a real failure
            raise KeyError("boom")
        return real_load(conn, game, ids, asset_id, published_at)

    monkeypatch.setattr(sync_module, "load_game", flaky)
    gh = FakeGithub()
    gh.releases = [(
        "v1", "2026-10-01T00:00:00Z",
        [("CPBL-2026-G1-G3-OpenData.zip", _zip([_game(2026, 1), _game(2026, 2), _game(2026, 3)]))],
    )]

    (report,) = sync(db, gh.client(), tmp_path)

    assert (report.inserted, report.rejected) == (2, 1)
    with db.cursor() as cur:
        cur.execute("SELECT seq FROM core.game ORDER BY seq")
        assert [r[0] for r in cur.fetchall()] == [1, 3]
        cur.execute(
            "SELECT severity, season, kind, seq, detail FROM raw.data_quality_issue"
            " WHERE issue_type = 'load_error'"
        )
        ((severity, season, kind, seq, detail),) = cur.fetchall()
        cur.execute("SELECT completed_at IS NOT NULL FROM raw.ingested_asset")
        assert cur.fetchone()[0] is True
    assert severity == "error"
    assert (season, kind, seq) == (2026, "regular", 2)
    assert detail["file"] == "CPBL-2026-G2.json"
    assert detail["error_class"] == "KeyError"
    assert "boom" in detail["message"]


def _odd(season: int, seq: int, code: str) -> dict:
    raw = _game(season, seq)
    raw["awayPAList"][0]["result"] = code
    return raw


def test_issues_of_a_skipped_older_game_are_not_kept(db, tmp_path: Path) -> None:
    gh = FakeGithub()
    gh.releases = [(
        "v2", "2026-11-01T00:00:00Z",
        [("CPBL-2026-G1-OpenData.zip", _zip([_odd(2026, 1, "NEW_A")]))],
    )]
    sync(db, gh.client(), tmp_path)

    # an older release shows up later; its copy of game 1 loses to the newer one
    gh.releases.append((
        "v1", "2026-09-01T00:00:00Z",
        [("CPBL-2026-G1-OpenData.zip", _zip([_odd(2026, 1, "OLD_B")]))],
    ))
    (report,) = sync(db, gh.client(), tmp_path)

    assert report.skipped == 1
    assert _count_issues(db, "detail::text LIKE '%OLD_B%'") == 0
    assert _count_issues(db, "detail::text LIKE '%NEW_A%'") == 1


def test_replaced_game_drops_issues_of_the_old_version(db, tmp_path: Path) -> None:
    gh = FakeGithub()
    gh.releases = [(
        "v1", "2026-09-01T00:00:00Z",
        [("CPBL-2026-G1-OpenData.zip", _zip([_odd(2026, 1, "OLD_B")]))],
    )]
    sync(db, gh.client(), tmp_path)
    assert _count_issues(db, "detail::text LIKE '%OLD_B%'") == 1

    gh.releases.append((
        "v2", "2026-11-01T00:00:00Z",
        [("CPBL-2026-G1-OpenData.zip", _zip([_game(2026, 1)]))],  # clean copy
    ))
    (report,) = sync(db, gh.client(), tmp_path)

    assert report.replaced == 1
    assert _count_issues(db, "detail::text LIKE '%OLD_B%'") == 0
    assert _count_issues(db, "asset_id = (SELECT id FROM raw.ingested_asset"
                             " WHERE release_tag = 'v1')") == 0
