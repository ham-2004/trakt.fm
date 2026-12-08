"""SQLite storage, through one aiosqlite connection for the bot's lifetime (S3)."""
import logging
import time
from typing import NamedTuple, Optional

import aiosqlite

logger = logging.getLogger("primetime.db")

SCHEMA_VERSION = 3
PRIVACY_LEVELS = ("public", "server", "private")
DEFAULT_PRIVACY = "server"
SERVICE_COLUMNS = {"trakt": "trakt_username", "letterboxd": "letterboxd_username"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS users (
    discord_id TEXT PRIMARY KEY,
    trakt_username TEXT UNIQUE,
    letterboxd_username TEXT UNIQUE,
    privacy TEXT NOT NULL DEFAULT 'server',
    trakt_synced_at TEXT,          -- watched_at of the newest saved history item
    last_sync_request REAL,        -- unix time of the last link or re-sync (cooldown, M5)
    left_at REAL                   -- unix time we first saw them in no shared server (retention)
);

CREATE TABLE IF NOT EXISTS shows (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT,
    title TEXT,
    season INTEGER,
    episode INTEGER,
    watched_at TEXT,
    trakt_id INTEGER UNIQUE,
    runtime INTEGER                -- minutes; NULL until known
);

CREATE TABLE IF NOT EXISTS movies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT,
    title TEXT,
    year INTEGER,
    watched_at TEXT,
    trakt_id INTEGER UNIQUE,
    runtime INTEGER                -- minutes; NULL until known
);

CREATE TABLE IF NOT EXISTS pending_codes (
    discord_id TEXT NOT NULL,
    service TEXT NOT NULL,
    username TEXT NOT NULL,
    code TEXT NOT NULL,
    expires_at REAL NOT NULL,
    PRIMARY KEY (discord_id, service)
);

CREATE INDEX IF NOT EXISTS ix_shows_username ON shows(username);
CREATE INDEX IF NOT EXISTS ix_movies_username ON movies(username);
"""


class AlreadyLinked(Exception):
    """The account belongs to another Discord user."""


class Links(NamedTuple):
    trakt: Optional[str]
    letterboxd: Optional[str]
    privacy: str


class BoardRow(NamedTuple):
    discord_id: int
    username: str
    privacy: str
    movies: int
    shows: int


class Database:
    def __init__(self, path: str):
        self.path = path
        self.conn: Optional[aiosqlite.Connection] = None

    async def connect(self):
        self.conn = await aiosqlite.connect(self.path)
        await self.conn.execute("PRAGMA journal_mode=WAL")
        await self._migrate()

    async def close(self):
        if self.conn:
            await self.conn.close()
            self.conn = None

    async def _migrate(self):
        tables = {row[0] async for row in await self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        version = None
        if "meta" in tables:
            row = await (await self.conn.execute("SELECT value FROM meta WHERE key='schema_version'")).fetchone()
            version = int(row[0]) if row else None

        if "users" in tables and version is None:
            # Version 1 links were never verified and could point several Discord users at one
            # account (M1), so they are dropped along with their history. Users re-link with .link.
            logger.warning("Upgrading database: removing unverified links and their history")
            await self.conn.executescript("DROP TABLE users; DELETE FROM shows; DELETE FROM movies;")

        await self.conn.executescript(SCHEMA)
        for table in ("movies", "shows"):  # Version 3 added runtimes
            columns = [row[1] async for row in await self.conn.execute(f"PRAGMA table_info({table})")]
            if "runtime" not in columns:
                await self.conn.execute(f"ALTER TABLE {table} ADD COLUMN runtime INTEGER")
        await self.conn.execute("INSERT OR REPLACE INTO meta VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
        await self.conn.commit()

    # --- Links and privacy ---

    async def get_links(self, discord_id: int) -> Optional[Links]:
        row = await (await self.conn.execute(
            "SELECT trakt_username, letterboxd_username, privacy FROM users WHERE discord_id = ?",
            (str(discord_id),))).fetchone()
        return Links(*row) if row else None

    async def owner_of(self, service: str, username: str) -> Optional[int]:
        column = SERVICE_COLUMNS[service]
        row = await (await self.conn.execute(
            f"SELECT discord_id FROM users WHERE {column} = ?", (username,))).fetchone()
        return int(row[0]) if row else None

    async def link(self, discord_id: int, service: str, username: str):
        """Links an account. Raises AlreadyLinked if another Discord user holds it."""
        owner = await self.owner_of(service, username)
        if owner is not None and owner != discord_id:
            raise AlreadyLinked()
        column = SERVICE_COLUMNS[service]
        links = await self.get_links(discord_id)
        old = getattr(links, service) if links else None
        try:
            await self.conn.execute(
                f"INSERT INTO users (discord_id, {column}) VALUES (?, ?) "
                f"ON CONFLICT(discord_id) DO UPDATE SET {column} = excluded.{column}",
                (str(discord_id), username))
        except aiosqlite.IntegrityError as e:  # Lost a race for the same account
            raise AlreadyLinked() from e
        if service == "trakt" and old and old != username:
            await self._delete_history(old)
            await self.conn.execute("UPDATE users SET trakt_synced_at = NULL WHERE discord_id = ?",
                                    (str(discord_id),))
        await self.conn.execute("DELETE FROM pending_codes WHERE discord_id = ? AND service = ?",
                                (str(discord_id), service))
        await self.conn.commit()

    async def unlink(self, discord_id: int, service: str) -> Optional[str]:
        """Removes one link and, for Trakt, all its history (M6). Returns the old username."""
        links = await self.get_links(discord_id)
        username = getattr(links, service) if links else None
        if not username:
            return None
        column = SERVICE_COLUMNS[service]
        await self.conn.execute(f"UPDATE users SET {column} = NULL WHERE discord_id = ?", (str(discord_id),))
        if service == "trakt":
            await self._delete_history(username)
            await self.conn.execute("UPDATE users SET trakt_synced_at = NULL WHERE discord_id = ?",
                                    (str(discord_id),))
        await self.conn.commit()
        return username

    async def forget(self, discord_id: int):
        """Deletes everything held on a Discord user: links, history, privacy, pending codes (M6)."""
        links = await self.get_links(discord_id)
        if links and links.trakt:
            await self._delete_history(links.trakt)
        await self.conn.execute("DELETE FROM users WHERE discord_id = ?", (str(discord_id),))
        await self.conn.execute("DELETE FROM pending_codes WHERE discord_id = ?", (str(discord_id),))
        await self.conn.commit()

    async def set_privacy(self, discord_id: int, level: str):
        if level not in PRIVACY_LEVELS:
            raise ValueError(level)
        await self.conn.execute(
            "INSERT INTO users (discord_id, privacy) VALUES (?, ?) "
            "ON CONFLICT(discord_id) DO UPDATE SET privacy = excluded.privacy", (str(discord_id), level))
        await self.conn.commit()

    # --- Ownership codes (Letterboxd) ---

    async def put_code(self, discord_id: int, service: str, username: str, code: str, ttl: float):
        await self.conn.execute("INSERT OR REPLACE INTO pending_codes VALUES (?, ?, ?, ?, ?)",
                                (str(discord_id), service, username, code, time.time() + ttl))
        await self.conn.commit()

    async def get_code(self, discord_id: int, service: str) -> Optional[tuple[str, str]]:
        """(username, code) if a code is pending and unexpired."""
        row = await (await self.conn.execute(
            "SELECT username, code FROM pending_codes WHERE discord_id = ? AND service = ? AND expires_at > ?",
            (str(discord_id), service, time.time()))).fetchone()
        return (row[0], row[1]) if row else None

    async def purge_expired_codes(self):
        await self.conn.execute("DELETE FROM pending_codes WHERE expires_at <= ?", (time.time(),))
        await self.conn.commit()

    # --- History ---

    async def save_history(self, discord_id: int, username: str, entries: list[dict]) -> int:
        """Saves Trakt history entries, skipping ones already stored. Returns how many were new."""
        added, newest = 0, None
        for entry in entries:
            watched_at, trakt_id = entry.get("watched_at"), entry.get("id")
            if not watched_at or trakt_id is None:
                continue
            if isinstance(entry.get("movie"), dict):
                movie, table = entry["movie"], "movies"
                runtime = movie.get("runtime")
                cursor = await self.conn.execute(
                    "INSERT OR IGNORE INTO movies (username, title, year, watched_at, trakt_id, runtime) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (username, movie.get("title"), movie.get("year"), watched_at, trakt_id, runtime))
            elif isinstance(entry.get("episode"), dict):
                show, episode, table = entry.get("show") or {}, entry["episode"], "shows"
                runtime = episode.get("runtime")
                cursor = await self.conn.execute(
                    "INSERT OR IGNORE INTO shows (username, title, season, episode, watched_at, trakt_id, runtime) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (username, show.get("title"), episode.get("season"), episode.get("number"), watched_at, trakt_id,
                     runtime))
            else:
                continue
            added += cursor.rowcount
            if not cursor.rowcount and runtime is not None:
                await self.conn.execute(f"UPDATE {table} SET runtime = ? WHERE trakt_id = ? AND runtime IS NULL",
                                        (runtime, trakt_id))
            newest = max(newest or watched_at, watched_at)
        if newest:
            await self.conn.execute(
                "UPDATE users SET trakt_synced_at = MAX(COALESCE(trakt_synced_at, ''), ?) "
                "WHERE discord_id = ? AND trakt_username = ?", (newest, str(discord_id), username))
        await self.conn.commit()
        return added

    async def replace_history(self, discord_id: int, username: str, entries: list[dict]) -> int:
        """Swaps the saved history for a complete fresh copy, in one transaction. Catches watches logged
        with an earlier date and ones deleted on Trakt, which an incremental sync can't see."""
        await self._delete_history(username)
        await self.conn.execute("UPDATE users SET trakt_synced_at = NULL WHERE discord_id = ?", (str(discord_id),))
        return await self.save_history(discord_id, username, entries)  # Commits

    async def _delete_history(self, username: str):
        await self.conn.execute("DELETE FROM movies WHERE username = ?", (username,))
        await self.conn.execute("DELETE FROM shows WHERE username = ?", (username,))

    async def counts(self, username: str) -> tuple[int, int]:
        movies = await (await self.conn.execute("SELECT COUNT(*) FROM movies WHERE username = ?", (username,))).fetchone()
        shows = await (await self.conn.execute("SELECT COUNT(*) FROM shows WHERE username = ?", (username,))).fetchone()
        return movies[0], shows[0]

    async def watch_totals(self, username: str) -> tuple[int, int, int, int]:
        """(movies, episodes, movie minutes, episode minutes) from saved history."""
        totals = []
        for table in ("movies", "shows"):
            row = await (await self.conn.execute(
                f"SELECT COUNT(*), COALESCE(SUM(runtime), 0) FROM {table} WHERE username = ?", (username,))).fetchone()
            totals.append(row)
        (movies, movie_minutes), (episodes, episode_minutes) = totals
        return movies, episodes, movie_minutes, episode_minutes

    async def missing_runtimes(self, username: str) -> int:
        row = await (await self.conn.execute(
            "SELECT (SELECT COUNT(*) FROM movies WHERE username = ? AND runtime IS NULL) + "
            "(SELECT COUNT(*) FROM shows WHERE username = ? AND runtime IS NULL)", (username, username))).fetchone()
        return row[0]

    async def board_candidates(self) -> list[BoardRow]:
        """Every Trakt-linked user who hasn't chosen private, with their counts."""
        rows = await (await self.conn.execute("""
            SELECT u.discord_id, u.trakt_username, u.privacy,
                   (SELECT COUNT(*) FROM movies m WHERE m.username = u.trakt_username),
                   (SELECT COUNT(*) FROM shows s WHERE s.username = u.trakt_username)
            FROM users u
            WHERE u.trakt_username IS NOT NULL AND u.privacy != 'private'
        """)).fetchall()
        return [BoardRow(int(r[0]), r[1], r[2], r[3], r[4]) for r in rows]

    # --- Sync bookkeeping ---

    async def claim_sync(self, discord_id: int, cooldown: float) -> float:
        """Starts a sync window. Returns 0 if allowed, else the seconds left on the cooldown."""
        row = await (await self.conn.execute(
            "SELECT last_sync_request FROM users WHERE discord_id = ?", (str(discord_id),))).fetchone()
        now = time.time()
        if row and row[0] and now - row[0] < cooldown:
            return cooldown - (now - row[0])
        await self.conn.execute(
            "INSERT INTO users (discord_id, last_sync_request) VALUES (?, ?) "
            "ON CONFLICT(discord_id) DO UPDATE SET last_sync_request = excluded.last_sync_request",
            (str(discord_id), now))
        await self.conn.commit()
        return 0

    async def release_sync(self, discord_id: int):
        """Gives back a cooldown that was claimed for a link that didn't happen."""
        await self.conn.execute("UPDATE users SET last_sync_request = NULL WHERE discord_id = ?", (str(discord_id),))
        await self.conn.commit()

    async def trakt_users_to_sync(self) -> list[tuple[int, str, Optional[str]]]:
        rows = await (await self.conn.execute(
            "SELECT discord_id, trakt_username, trakt_synced_at FROM users "
            "WHERE trakt_username IS NOT NULL AND left_at IS NULL")).fetchall()
        return [(int(r[0]), r[1], r[2]) for r in rows]

    # --- Retention ---

    async def all_user_ids(self) -> list[int]:
        return [int(r[0]) for r in await (await self.conn.execute("SELECT discord_id FROM users")).fetchall()]

    async def mark_presence(self, discord_id: int, in_a_server: bool):
        if in_a_server:
            await self.conn.execute("UPDATE users SET left_at = NULL WHERE discord_id = ?", (str(discord_id),))
        else:
            await self.conn.execute("UPDATE users SET left_at = COALESCE(left_at, ?) WHERE discord_id = ?",
                                    (time.time(), str(discord_id)))
        await self.conn.commit()

    async def expire_history(self, older_than: float) -> int:
        """Deletes history for users who have been in no shared server since `older_than`."""
        rows = await (await self.conn.execute(
            "SELECT discord_id, trakt_username FROM users "
            "WHERE left_at IS NOT NULL AND left_at < ? AND trakt_username IS NOT NULL", (older_than,))).fetchall()
        for discord_id, username in rows:
            await self._delete_history(username)
            await self.conn.execute("UPDATE users SET trakt_synced_at = NULL WHERE discord_id = ?", (discord_id,))
        await self.conn.commit()
        return len(rows)
