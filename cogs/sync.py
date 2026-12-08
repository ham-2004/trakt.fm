"""Background jobs: keep history current (S4) and apply the data rules (retention, expired codes)."""
import logging
import time

from discord.ext import commands, tasks

import config
from api import trakt_api
from utils.privacy import in_any_server

logger = logging.getLogger("primetime.sync")

# A user can't watch 500 things in 30 minutes, so incremental syncs need only a few pages.
INCREMENTAL_MAX_PAGES = 5


class SyncCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.backfilled: set[str] = set()  # Users already re-fetched once for missing runtimes
        self.sync_history.start()
        self.housekeeping.start()

    def cog_unload(self):
        self.sync_history.cancel()
        self.housekeeping.cancel()

    @tasks.loop(minutes=config.SYNC_INTERVAL_MINUTES)
    async def sync_history(self):
        changed = 0
        for discord_id, username, since in await self.bot.db.trakt_users_to_sync():
            try:
                changed += await self._sync_user(discord_id, username, since)
            except Exception:  # One user's bad data must not stop everyone else's sync
                logger.exception("History sync failed for user %s", discord_id)
        if changed:
            logger.info("History sync updated %s users", changed)

    async def _sync_user(self, discord_id: int, username: str, since) -> int:
        """Returns 1 if the saved history changed.

        Trakt's history total is one cheap request. If it matches what we hold, there's nothing to do.
        If not, and the account is small enough, re-read it all: watches can be logged with an earlier
        date or deleted, and an incremental "newer than X" sync misses both. Very large accounts fall
        back to incremental syncs to stay inside the rate limit (M5)."""
        db, web = self.bot.db, self.bot.web
        remote = await trakt_api.count(web, username, "history")
        if remote is None:
            return 0
        saved = sum(await db.counts(username))
        needs_runtimes = username not in self.backfilled and await db.missing_runtimes(username)
        if remote == saved and not needs_runtimes:
            return 0
        self.backfilled.add(username)

        if remote <= config.FIRST_SYNC_MAX_PAGES * config.SYNC_PAGE_SIZE:
            entries = await trakt_api.fetch_new_history(web, username, None, max_pages=config.FIRST_SYNC_MAX_PAGES)
            if len(entries) >= remote:
                await db.replace_history(discord_id, username, entries)
                return 1
            # A page failed part-way: keep what we have and add what we got
            return int(await db.save_history(discord_id, username, entries) > 0)

        pages = INCREMENTAL_MAX_PAGES if since else config.FIRST_SYNC_MAX_PAGES
        entries = await trakt_api.fetch_new_history(web, username, since, max_pages=pages)
        return int(await db.save_history(discord_id, username, entries) > 0)

    @tasks.loop(hours=24)
    async def housekeeping(self):
        db = self.bot.db
        await db.purge_expired_codes()
        for discord_id in await db.all_user_ids():
            await db.mark_presence(discord_id, in_any_server(self.bot, discord_id))
        expired = await db.expire_history(time.time() - config.RETENTION_DAYS * 86400)
        if expired:
            logger.info("Deleted history for %s users who left every server %s+ days ago",
                        expired, config.RETENTION_DAYS)

    @sync_history.before_loop
    @housekeeping.before_loop
    async def _wait_until_ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(SyncCog(bot))
