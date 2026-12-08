import asyncio
import logging
import math
import sys
from logging.handlers import RotatingFileHandler

import discord
from discord.ext import commands

import config
from api.http import HttpClient
from database.database import Database
from utils.embeds import error_embed

logger = logging.getLogger("primetime")

EXTENSIONS = ["cogs.router", "cogs.sync", "cogs.admin"]


def setup_logging():
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    file_handler = RotatingFileHandler(config.LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
    stream_handler = logging.StreamHandler(sys.stdout)
    for handler in (file_handler, stream_handler):
        handler.setFormatter(formatter)
    logging.basicConfig(level=logging.INFO, handlers=[file_handler, stream_handler])


class PrimetimeBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True  # `.` prefix commands
        intents.members = True          # Privacy checks and per-server leaderboards
        super().__init__(command_prefix=config.PREFIX, intents=intents, help_command=None)
        self.web = HttpClient()
        self.db = Database(config.DB_FILE)

    async def setup_hook(self):
        await self.web.start()
        await self.db.connect()
        for extension in EXTENSIONS:
            await self.load_extension(extension)
        # Once per process start, never on reconnect (S6). The owner can also run `.sync`.
        synced = await self.tree.sync()
        logger.info("Synced %s slash commands", len(synced))

    async def close(self):
        await super().close()
        await self.web.close()
        await self.db.close()

    async def on_ready(self):
        logger.info("Online as %s in %s servers", self.user, len(self.guilds))

    async def on_command_error(self, ctx: commands.Context, error: commands.CommandError):
        if isinstance(error, commands.HybridCommandError):
            error = error.original
        if isinstance(error, (commands.CommandNotFound, commands.NotOwner)):
            return
        if isinstance(error, commands.CommandOnCooldown):
            return await ctx.send(embed=error_embed(f"Try again in {math.ceil(error.retry_after)}s.",
                                                    title="Slow down"), delete_after=5, ephemeral=True)
        if isinstance(error, (commands.UserInputError, discord.app_commands.TransformerError)):
            usage = f"`{ctx.prefix}{ctx.command.qualified_name} {ctx.command.signature}`" if ctx.command else ""
            return await ctx.send(embed=error_embed(f"That didn't look right. Usage: {usage}\n"
                                                    f"See `{config.PREFIX}help`.", title="Check the command"))
        if isinstance(error, commands.CheckFailure):
            return
        original = getattr(error, "original", error)
        logger.error("Command %s failed", ctx.command, exc_info=(type(original), original, original.__traceback__))
        await ctx.send(embed=error_embed("Something went wrong. Please try again later.", title="Error"))


async def main():
    setup_logging()
    missing = config.missing_settings()
    if missing:
        logger.critical("Missing settings in .env: %s. See .env.example.", ", ".join(missing))
        sys.exit(1)
    async with PrimetimeBot() as bot:
        await bot.start(config.DISCORD_TOKEN)


if __name__ == "__main__":
    asyncio.run(main())
