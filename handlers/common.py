"""Shared by every handler: who a command is about, and whether the caller may see it."""
from datetime import datetime
from typing import NamedTuple, Optional
from urllib.parse import quote

import discord
from discord.ext import commands

from api import tmdb_api
from api.http import image_host_allowed
from utils.embeds import clean, not_linked_embed, not_shared_embed
from utils.privacy import can_view


class Target(NamedTuple):
    user: discord.abc.User
    service: str   # 'trakt' or 'letterboxd'
    username: str


def choose_service(links, source: Optional[str]) -> str:
    """Trakt by default; Letterboxd when asked for, or when it's the only account linked."""
    if source == "lb":
        return "letterboxd"
    if source == "trakt":
        return "trakt"
    if links and not links.trakt and links.letterboxd:
        return "letterboxd"
    return "trakt"


async def resolve(ctx: commands.Context, member: Optional[discord.abc.User] = None,
                  source: Optional[str] = None) -> Optional[Target]:
    """The account a command should show, after the privacy check. Replies and returns None if
    there's nothing to show. For other people the reply is the same whether they are private or
    unlinked, so it never reveals whether an account exists."""
    target = member or ctx.author
    links = await ctx.bot.db.get_links(target.id)
    service = choose_service(links, source)
    username = getattr(links, service) if links else None

    if target.id == ctx.author.id:
        if not username:
            await ctx.send(embed=not_linked_embed(service))
            return None
    elif not username or not can_view(ctx.bot, ctx.author.id, target.id, links.privacy):
        await ctx.send(embed=not_shared_embed(target))
        return None
    return Target(target, service, username)


def media_title(item: dict) -> str:
    title = clean(item.get("title") or "Unknown")
    year = item.get("year")
    return f"{title} ({year})" if year else title


def plain_title(item: dict) -> str:
    """Unescaped, for drawing on images."""
    year = item.get("year")
    title = item.get("title") or "Unknown"
    return f"{title} ({year})" if year else title


def trakt_url(kind: str, item: dict) -> Optional[str]:
    slug = (item.get("ids") or {}).get("slug")
    return f"https://trakt.tv/{kind}s/{quote(str(slug), safe='')}" if slug else None


def profile_url(service: str, username: str) -> str:
    if service == "letterboxd":
        return f"https://letterboxd.com/{quote(username, safe='')}/"
    return f"https://trakt.tv/users/{quote(username, safe='')}"


def letterboxd_link(url) -> Optional[str]:
    """Only real letterboxd.com links from the feed make it into an embed."""
    return url if isinstance(url, str) and url.startswith("https://letterboxd.com/") else None


async def trakt_poster(web, kind: str, item: dict) -> Optional[str]:
    ids = item.get("ids") or {}
    return await tmdb_api.get_poster(web, "movie" if kind == "movie" else "tv", tmdb_id=ids.get("tmdb"),
                                     title=item.get("title"), year=item.get("year"))


async def letterboxd_poster(web, entry: dict) -> Optional[str]:
    url = entry.get("poster_url")
    if url and image_host_allowed(url):
        return url
    return await tmdb_api.get_poster(web, "movie", tmdb_id=entry.get("tmdb_id"), title=entry.get("title"),
                                     year=entry.get("year"))


def discord_time(dt: Optional[datetime], style: str = "f") -> str:
    return f"<t:{int(dt.timestamp())}:{style}>" if dt else "an unknown time"


def set_author(embed: discord.Embed, heading: str, user: discord.abc.User, url: Optional[str] = None):
    embed.set_author(name=f"{heading} • {user.display_name}", icon_url=user.display_avatar.url, url=url)
