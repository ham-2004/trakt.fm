"""Every user command lives here. Each is a `.` prefix command and a `/` command with the same name;
the work happens in handlers/."""
from typing import Literal, Optional

import discord
from discord import app_commands
from discord.ext import commands

from handlers import accounts, activity, help as help_handler, stats

Source = Optional[Literal["trakt", "lb"]]


def everywhere(func):
    """Usable in servers, DMs and group DMs, from a server install or a user install."""
    func = app_commands.allowed_installs(guilds=True, users=True)(func)
    return app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)(func)


class Router(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    # --- Watching ---

    @commands.hybrid_command(name="nw", description="What you're watching now, or your last watch")
    @app_commands.describe(user="Someone else (if they share their watching)")
    @everywhere
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def nw(self, ctx, user: Optional[discord.User] = None):
        await activity.now_watching(ctx, user)

    @commands.hybrid_command(name="watched", aliases=["w"], description="Your last watch")
    @app_commands.describe(source="Trakt or Letterboxd", user="Someone else (if they share their watching)")
    @everywhere
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def watched(self, ctx, source: Source = None, user: Optional[discord.User] = None):
        await activity.watched(ctx, source, user)

    @commands.hybrid_command(name="grid", aliases=["g"], description="Poster grid of the 6 latest watches")
    @app_commands.describe(kind="Movies, shows or Letterboxd", user="Someone else (if they share their watching)")
    @everywhere
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def grid(self, ctx, kind: Optional[Literal["movies", "shows", "lb"]] = None,
                   user: Optional[discord.User] = None):
        await activity.grid(ctx, kind, user)

    @commands.hybrid_command(name="wl", description="A Trakt watchlist, page by page")
    @app_commands.describe(source="Trakt or Letterboxd", user="Someone else (if they share their watching)")
    @everywhere
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def wl(self, ctx, source: Source = None, user: Optional[discord.User] = None):
        await activity.watchlist(ctx, source, user)

    @commands.hybrid_command(name="pick", description="A random title from a Trakt watchlist")
    @app_commands.describe(user="Someone else (if they share their watching)")
    @everywhere
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def pick(self, ctx, user: Optional[discord.User] = None):
        await activity.pick(ctx, user)

    # --- Stats ---

    @commands.hybrid_command(name="card", aliases=["c"], description="A stats card")
    @app_commands.describe(source="Trakt or Letterboxd", user="Someone else (if they share their watching)")
    @everywhere
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def card(self, ctx, source: Source = None, user: Optional[discord.User] = None):
        await stats.card(ctx, source, user)

    @commands.hybrid_command(name="vs", description="Compare watch time with someone")
    @app_commands.describe(user="Who to compare with")
    @everywhere
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def vs(self, ctx, user: discord.User):
        await stats.versus(ctx, user)

    @commands.hybrid_command(name="board", description="This server's leaderboard")
    @everywhere
    @commands.cooldown(1, 15, commands.BucketType.guild)
    async def board(self, ctx):
        await stats.board(ctx)

    @commands.hybrid_command(name="trending", description="What's trending on Trakt")
    @everywhere
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def trending(self, ctx):
        await stats.trending(ctx)

    # --- Account ---

    @commands.hybrid_command(name="link", description="Link your Trakt or Letterboxd account")
    @app_commands.describe(service="Which service", username="Letterboxd username, or 'verify' to finish")
    @everywhere
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def link(self, ctx, service: Literal["trakt", "lb"], username: Optional[str] = None):
        await accounts.link(ctx, service, username)

    @commands.hybrid_command(name="unlink", description="Unlink an account and delete its saved history")
    @app_commands.describe(source="Leave empty to unlink both")
    @everywhere
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def unlink(self, ctx, source: Source = None):
        await accounts.unlink(ctx, source)

    @commands.hybrid_command(name="privacy", description="Choose who can see your watching")
    @app_commands.describe(level="public, server (default) or private")
    @everywhere
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def privacy(self, ctx, level: Optional[Literal["public", "server", "private"]] = None):
        await accounts.privacy(ctx, level)

    @commands.hybrid_command(name="forget", description="Delete everything the bot holds on you")
    @everywhere
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def forget(self, ctx):
        await accounts.forget(ctx)

    @commands.hybrid_command(name="help", description="How to use the bot")
    @everywhere
    async def help(self, ctx):
        await help_handler.show_help(ctx)

    # --- Old names, kept as hidden prefix commands ---

    @commands.command(name="tset", hidden=True)
    async def tset(self, ctx, *, _ignored: str = None):
        await accounts.link(ctx, "trakt")

    @commands.command(name="tr", hidden=True)
    async def tr(self, ctx, user: Optional[discord.User] = None):
        await activity.watched(ctx, "trakt", user)

    @commands.command(name="t6", hidden=True)
    async def t6(self, ctx, user: Optional[discord.User] = None):
        await activity.grid(ctx, "movies", user)

    @commands.command(name="t6s", hidden=True)
    async def t6s(self, ctx, user: Optional[discord.User] = None):
        await activity.grid(ctx, "shows", user)

    @commands.command(name="tw", hidden=True)
    async def tw(self, ctx, user: Optional[discord.User] = None):
        await activity.watchlist(ctx, "trakt", user)

    @commands.command(name="lbset", hidden=True)
    async def lbset(self, ctx, username: Optional[str] = None):
        await accounts.link(ctx, "lb", username)

    @commands.command(name="lbunlink", hidden=True)
    async def lbunlink(self, ctx):
        await accounts.unlink(ctx, "lb")

    @commands.command(name="lbr", hidden=True)
    async def lbr(self, ctx, user: Optional[discord.User] = None):
        await activity.watched(ctx, "lb", user)

    @commands.command(name="lb6", hidden=True)
    async def lb6(self, ctx, user: Optional[discord.User] = None):
        await activity.grid(ctx, "lb", user)

    @commands.command(name="lbw", hidden=True)
    async def lbw(self, ctx):
        await activity.watchlist(ctx, "lb")

    @commands.command(name="lbprofile", hidden=True)
    async def lbprofile(self, ctx):
        await stats.card(ctx, "lb")


async def setup(bot):
    await bot.add_cog(Router(bot))
