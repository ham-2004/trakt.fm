"""M1: one account per Discord user. M6: unlink and forget really delete. Plus the v1 upgrade."""
import sqlite3
import time

import pytest

from database.database import AlreadyLinked, Database


def history(n, start_id=1, kind="movie"):
    entries = []
    for i in range(n):
        entry = {"id": start_id + i, "watched_at": f"2026-01-{i + 1:02d}T20:00:00.000Z"}
        if kind == "movie":
            entry["movie"] = {"title": f"Film {i}", "year": 2020}
        else:
            entry["show"] = {"title": "Show"}
            entry["episode"] = {"season": 1, "number": i + 1}
        entries.append(entry)
    return entries


async def test_second_user_cannot_link_a_taken_account(db):
    await db.link(1, "trakt", "sean")
    with pytest.raises(AlreadyLinked):
        await db.link(2, "trakt", "sean")
    await db.link(1, "letterboxd", "dave")
    with pytest.raises(AlreadyLinked):
        await db.link(2, "letterboxd", "dave")


async def test_relinking_own_account_is_fine(db):
    await db.link(1, "trakt", "sean")
    await db.link(1, "trakt", "sean")
    assert (await db.get_links(1)).trakt == "sean"


async def test_save_history_counts_new_items_and_ignores_duplicates(db):
    await db.link(1, "trakt", "sean")
    assert await db.save_history(1, "sean", history(3) + history(2, 100, "episode")) == 5
    assert await db.save_history(1, "sean", history(3)) == 0
    assert await db.counts("sean") == (3, 2)


async def test_unlink_deletes_history(db):
    await db.link(1, "trakt", "sean")
    await db.save_history(1, "sean", history(5))
    assert await db.unlink(1, "trakt") == "sean"
    assert await db.counts("sean") == (0, 0)
    assert (await db.get_links(1)).trakt is None


async def test_forget_leaves_no_trace(db):
    await db.link(1, "trakt", "sean")
    await db.link(1, "letterboxd", "dave")
    await db.set_privacy(1, "public")
    await db.save_history(1, "sean", history(5) + history(3, 100, "episode"))
    await db.put_code(1, "letterboxd", "dave", "primetime-abc123", 900)

    await db.forget(1)

    for table, in await (await db.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")).fetchall():
        if table == "meta":
            continue
        for row in await (await db.conn.execute(f"SELECT * FROM {table}")).fetchall():
            values = {str(v) for v in row}
            assert not values & {"1", "sean", "dave", "primetime-abc123"}, (table, row)


async def test_board_candidates_skip_private_users(db):
    await db.link(1, "trakt", "sean")
    await db.link(2, "trakt", "kim")
    await db.set_privacy(2, "private")
    assert [r.username for r in await db.board_candidates()] == ["sean"]


async def test_resync_cooldown(db):
    assert await db.claim_sync(1, 3600) == 0
    assert await db.claim_sync(1, 3600) > 3500
    await db.release_sync(1)
    assert await db.claim_sync(1, 3600) == 0


async def test_codes_expire(db):
    await db.put_code(1, "letterboxd", "dave", "primetime-abc123", ttl=-1)
    assert await db.get_code(1, "letterboxd") is None


async def test_history_expires_for_users_who_left(db):
    await db.link(1, "trakt", "sean")
    await db.save_history(1, "sean", history(3))
    await db.mark_presence(1, in_a_server=False)
    assert await db.expire_history(time.time() - 90 * 86400) == 0  # Not 90 days yet
    assert await db.expire_history(time.time() + 1) == 1
    assert await db.counts("sean") == (0, 0)
    assert await db.trakt_users_to_sync() == []  # Not re-synced while away


async def test_upgrade_drops_unverified_v1_links(tmp_path):
    path = str(tmp_path / "old.db")
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE users (discord_id TEXT PRIMARY KEY, trakt_username TEXT, letterboxd_username TEXT);
        CREATE TABLE shows (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT, title TEXT, season INTEGER,
                            episode INTEGER, watched_at TEXT, trakt_id INTEGER UNIQUE);
        CREATE TABLE movies (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT, title TEXT, year INTEGER,
                             watched_at TEXT, trakt_id INTEGER UNIQUE);
        INSERT INTO users VALUES ('1', 'same', NULL), ('2', 'same', NULL);
        INSERT INTO movies (username, title, trakt_id) VALUES ('same', 'Film', 1);
    """)
    old.commit()
    old.close()

    database = Database(path)
    await database.connect()
    try:
        assert await database.get_links(1) is None
        assert await database.counts("same") == (0, 0)
        await database.link(1, "trakt", "same")
        with pytest.raises(AlreadyLinked):
            await database.link(2, "trakt", "same")
    finally:
        await database.close()
