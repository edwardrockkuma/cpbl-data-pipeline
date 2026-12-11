"""Tests for per-game replacement loading."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from cpbl_pipeline.load import load_game, record_issues
from cpbl_pipeline.model import Issue
from cpbl_pipeline.parse import parse_game
from cpbl_pipeline.players import resolve_player_ids

FIXTURE = Path(__file__).parent / "fixtures" / "game_small.json"
NOV = datetime(2026, 11, 1, tzinfo=timezone.utc)
AUG = datetime(2026, 8, 1, tzinfo=timezone.utc)


def _raw() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _parsed(raw: dict):
    game, _ = parse_game(raw, "regular")
    ids, _ = resolve_player_ids(game)
    return game, ids


def _asset(conn, name: str = "a.zip", published_at: datetime = NOV) -> int:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO raw.ingested_asset (release_tag, asset_name, published_at,"
            " sha256, game_count, rejected_count, issue_count)"
            " VALUES ('v', %s, %s, 'x', 1, 0, 0) RETURNING id",
            (name, published_at),
        )
        asset_id = cur.fetchone()[0]
    conn.commit()
    return asset_id


def _count(conn, table: str) -> int:
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) FROM {table}")
        n = cur.fetchone()[0]
    conn.commit()  # keep the connection idle: load_game requires it
    return n


def test_load_inserts_all_rows(db):
    game, ids = _parsed(_raw())
    asset = _asset(db)
    assert load_game(db, game, ids, asset, NOV) == "inserted"

    sides = (game.away, game.home)
    pas = [pa for s in sides for pa in s.pas]
    events = [e for pa in pas for e in pa.events]
    assert _count(db, "core.game") == 1
    assert _count(db, "core.batting_box") == sum(len(s.batting) for s in sides)
    assert _count(db, "core.pitching_box") == sum(len(s.pitching) for s in sides)
    assert _count(db, "core.plate_appearance") == len(pas)
    assert _count(db, "core.pa_event") == len(events)
    assert _count(db, "core.pitch") == sum(e.type == "PITCH" for e in events)
    assert _count(db, "core.runner") == sum(len(e.runners) for e in events)
    assert _count(db, "core.player") >= 1
    with db.cursor() as cur:
        cur.execute("SELECT count(*) FROM core.plate_appearance WHERE batter_id IS NULL")
        assert cur.fetchone()[0] == 0
        cur.execute("SELECT source_asset_id FROM core.game")
        assert cur.fetchone()[0] == asset


def test_reload_same_game_replaces(db):
    game, ids = _parsed(_raw())
    asset = _asset(db)
    load_game(db, game, ids, asset, NOV)
    before = {t: _count(db, t) for t in ("core.plate_appearance", "core.pitch", "core.pa_event")}
    assert load_game(db, game, ids, asset, NOV) == "replaced"
    assert _count(db, "core.game") == 1
    assert before == {t: _count(db, t) for t in before}


def test_older_release_does_not_overwrite_newer(db):
    new_raw = _raw()
    new_raw["stadium"] = "NEW PARK"
    old_raw = copy.deepcopy(new_raw)
    old_raw["stadium"] = "OLD PARK"

    g_new, ids_new = _parsed(new_raw)
    g_old, ids_old = _parsed(old_raw)
    a_new = _asset(db, "new.zip", NOV)
    a_old = _asset(db, "old.zip", AUG)

    assert load_game(db, g_new, ids_new, a_new, NOV) == "inserted"
    assert load_game(db, g_old, ids_old, a_old, AUG) == "skipped_newer_exists"
    with db.cursor() as cur:
        cur.execute("SELECT stadium, source_asset_id, source_published_at FROM core.game")
        assert cur.fetchone() == ("NEW PARK", a_new, NOV)


def test_newer_release_replaces_older(db):
    g_old, ids = _parsed(_raw())
    new_raw = _raw()
    new_raw["stadium"] = "NEW PARK"
    g_new, ids_new = _parsed(new_raw)
    load_game(db, g_old, ids, _asset(db, "old.zip", AUG), AUG)
    assert load_game(db, g_new, ids_new, _asset(db, "new.zip", NOV), NOV) == "replaced"
    with db.cursor() as cur:
        cur.execute("SELECT stadium FROM core.game")
        assert cur.fetchone()[0] == "NEW PARK"


def test_failure_rolls_back_whole_game(db):
    game, ids = _parsed(_raw())
    game.home.pas[0].events[0].type = None  # violates NOT NULL on pa_event.type
    with pytest.raises(Exception):
        load_game(db, game, ids, _asset(db), NOV)
    for table in ("core.game", "core.plate_appearance", "core.pitch", "core.batting_box"):
        assert _count(db, table) == 0


def test_player_name_history_kept(db):
    game, ids = _parsed(_raw())
    asset = _asset(db)
    load_game(db, game, ids, asset, NOV)
    pid = game.away.batting[0].player_id
    game.away.batting[0].name = "Renamed"
    load_game(db, game, ids, asset, NOV)
    with db.cursor() as cur:
        cur.execute("SELECT name FROM core.player WHERE player_id = %s", (pid,))
        assert cur.fetchone()[0] == "Renamed"
        cur.execute("SELECT count(*) FROM core.player_name WHERE player_id = %s", (pid,))
        assert cur.fetchone()[0] == 2


def test_record_issues_with_and_without_game_key(db):
    asset = _asset(db)
    record_issues(db, asset, (2026, "regular", 1), [Issue("warning", "x", {"a": 1})])
    record_issues(db, asset, None, [Issue("error", "y", {})])
    db.rollback()  # proves record_issues committed on its own
    with db.cursor() as cur:
        cur.execute("SELECT season, kind, seq, issue_type, detail FROM raw.data_quality_issue ORDER BY id")
        assert cur.fetchall() == [
            (2026, "regular", 1, "x", {"a": 1}),
            (None, None, None, "y", {}),
        ]


def _pending_caller_work(conn) -> int:
    """Insert an asset row and leave it uncommitted, as Task 8 would."""
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO raw.ingested_asset (release_tag, asset_name, published_at,"
            " sha256, game_count, rejected_count, issue_count)"
            " VALUES ('v', 'pending.zip', %s, 'x', 1, 0, 0) RETURNING id",
            (NOV,),
        )
        return cur.fetchone()[0]


def test_load_game_refuses_pending_caller_work_and_never_commits_it(db):
    game, ids = _parsed(_raw())
    pending_id = _pending_caller_work(db)
    with pytest.raises(RuntimeError, match="idle"):
        load_game(db, game, ids, pending_id, NOV)
    db.rollback()  # caller abandons its work; it must not have been committed
    assert _count(db, "raw.ingested_asset") == 0
    assert _count(db, "core.game") == 0


def test_record_issues_refuses_pending_caller_work_and_never_commits_it(db):
    pending_id = _pending_caller_work(db)
    with pytest.raises(RuntimeError, match="idle"):
        record_issues(db, pending_id, None, [Issue("error", "y", {})])
    db.rollback()
    assert _count(db, "raw.ingested_asset") == 0
    assert _count(db, "raw.data_quality_issue") == 0


def _game_named(name: str, seq: int, date: datetime | None):
    game, ids = _parsed(_raw())
    game.seq = seq
    game.date = date
    game.away.batting[0].name = name
    return game, ids, game.away.batting[0].player_id


def _player_name(conn, pid: str) -> str:
    with conn.cursor() as cur:
        cur.execute("SELECT name FROM core.player WHERE player_id = %s", (pid,))
        name = cur.fetchone()[0]
    conn.commit()
    return name


def test_older_game_does_not_revert_player_name(db):
    asset = _asset(db)
    late, ids, pid = _game_named("New Name", 1, datetime(2026, 9, 1))
    early, ids2, _ = _game_named("Old Name", 2, datetime(2026, 4, 1))
    load_game(db, late, ids, asset, NOV)
    load_game(db, early, ids2, asset, NOV)
    assert _player_name(db, pid) == "New Name"


def test_newer_game_updates_player_name(db):
    asset = _asset(db)
    early, ids, pid = _game_named("Old Name", 1, datetime(2026, 4, 1))
    late, ids2, _ = _game_named("New Name", 2, datetime(2026, 9, 1))
    load_game(db, early, ids, asset, NOV)
    load_game(db, late, ids2, asset, NOV)
    assert _player_name(db, pid) == "New Name"


def test_undated_game_never_overwrites_player_name(db):
    asset = _asset(db)
    dated, ids, pid = _game_named("Dated Name", 1, datetime(2026, 4, 1))
    undated, ids2, _ = _game_named("Undated Name", 2, None)
    load_game(db, dated, ids, asset, NOV)
    load_game(db, undated, ids2, asset, NOV)
    assert _player_name(db, pid) == "Dated Name"
