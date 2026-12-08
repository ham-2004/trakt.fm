import discord
from discord.utils import escape_markdown, escape_mentions

import config


def clean(text) -> str:
    """Escapes outside text (titles, usernames, display names) before it goes in an embed (M2):
    markdown, mentions, masked-link brackets and bare URLs, so only links the bot builds are clickable."""
    text = escape_markdown(escape_mentions(str(text)))
    text = text.replace("[", "\\[").replace("]", "\\]")
    return text.replace("://", ":​//")


def brand_embed(**kwargs) -> discord.Embed:
    """A standard primetime embed: brand colour and footer."""
    kwargs.setdefault("color", config.BRAND_COLOR)
    embed = discord.Embed(**kwargs)
    embed.set_footer(text=config.BRAND_FOOTER)
    return embed


def error_embed(description: str, title: str = "Error") -> discord.Embed:
    return discord.Embed(title=f"❌ {title}", description=description, color=discord.Color.red())


def success_embed(description: str, title: str = "Done") -> discord.Embed:
    return brand_embed(title=f"✅ {title}", description=description)


def info_embed(description: str, title: str = None) -> discord.Embed:
    return brand_embed(title=title, description=description)


def loading_embed(description: str) -> discord.Embed:
    return brand_embed(description=f"⏳ {description}")


def not_linked_embed(service: str) -> discord.Embed:
    """For the author themself. Others get not_shared_embed, which says nothing about accounts."""
    name = "Letterboxd" if service == "letterboxd" else "Trakt"
    arg = "lb <username>" if service == "letterboxd" else "trakt"
    return error_embed(f"You haven't linked a {name} account yet. Use `{config.PREFIX}link {arg}`.",
                       title="Not linked")


def not_shared_embed(member: discord.abc.User) -> discord.Embed:
    return info_embed(f"{clean(member.display_name)} hasn't shared their watching.")
