"""`.help` with a category menu."""
import discord
from discord.ext import commands

import config
from utils.embeds import brand_embed

CATEGORIES = {
    "Watching": [
        ("nw [@user]", "What you're watching now, or your last watch"),
        ("watched [trakt/lb] [@user]", "Your last watch. Short: `{p}w`"),
        ("grid [movies/shows/lb] [@user]", "Poster grid of your 6 latest. Short: `{p}g`"),
        ("wl [@user]", "Your Trakt watchlist, page by page"),
        ("pick [@user]", "A random title from a Trakt watchlist"),
    ],
    "Stats": [
        ("card [@user]", "Your stats card. Short: `{p}c`"),
        ("vs @user", "Compare watch time with someone"),
        ("board", "This server's leaderboard"),
        ("trending", "What's trending on Trakt"),
    ],
    "Account": [
        ("link trakt", "Link Trakt by signing in on trakt.tv"),
        ("link lb <username>", "Link Letterboxd with a one-time code"),
        ("unlink [trakt/lb]", "Unlink and delete your saved history"),
        ("privacy [public/server/private]", "Choose who can see your watching (default: server)"),
        ("forget", "Delete everything the bot holds on you"),
    ],
}


def overview_embed() -> discord.Embed:
    p = config.PREFIX
    embed = brand_embed(
        title=f"🎬 {config.BRAND_NAME}",
        description=(f"Shows what you're watching on Trakt and Letterboxd. Every command works with `{p}` "
                     f"or as a `/` command.\n\nStart with `{p}link trakt` or `{p}link lb <username>`, "
                     f"then try `{p}nw`.\n\nPick a category below."))
    for name, commands_ in CATEGORIES.items():
        embed.add_field(name=name, value=" ".join(f"`{p}{usage.split()[0]}`" for usage, _ in commands_), inline=False)
    return embed


def category_embed(name: str) -> discord.Embed:
    p = config.PREFIX
    embed = brand_embed(title=f"{name} commands")
    embed.description = "\n".join(f"`{p}{usage}`\n{text.format(p=p)}" for usage, text in CATEGORIES[name])
    return embed


class HelpView(discord.ui.View):
    def __init__(self, author_id: int):
        super().__init__(timeout=180)
        self.author_id = author_id
        self.message = None

    @discord.ui.select(placeholder="Choose a category", options=[
        discord.SelectOption(label="Overview", value="Overview"),
        *[discord.SelectOption(label=name, value=name) for name in CATEGORIES],
    ])
    async def choose(self, interaction: discord.Interaction, select: discord.ui.Select):
        value = select.values[0]
        embed = overview_embed() if value == "Overview" else category_embed(value)
        await interaction.response.edit_message(embed=embed, view=self)

    async def on_timeout(self):
        for child in self.children:
            child.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


async def show_help(ctx: commands.Context):
    view = HelpView(ctx.author.id)
    view.message = await ctx.send(embed=overview_embed(), view=view)
