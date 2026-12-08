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
        db, web = self.bot.db, self.bot.web
        total = 0
        for discord_id, username, since in await db.trakt_users_to_sync():
            try:
                if username not in self.backfilled and await db.missing_runtimes(username):
                    since = None  # Re-read history once to fill in runtimes saved before v3
                    self.backfilled.add(username)
                pages = INCREMENTAL_MAX_PAGES if since else config.FIRST_SYNC_MAX_PAGES
                entries = await trakt_api.fetch_new_history(web, username, since, max_pages=pages)
                total += await db.save_history(discord_id, username, entries)
            except Exception:  # One user's bad data must not stop everyone else's sync
                logger.exception("History sync failed for user %s", discord_id)
        if total:
            logger.info("History sync saved %s new items", total)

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
