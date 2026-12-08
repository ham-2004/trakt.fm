"""Numbers: .card, .vs, .board, .trending"""
import asyncio
from typing import NamedTuple, Optional

import discord
from discord.ext import commands

from api import trakt_api
from handlers.activity import letterboxd_off_embed, load_failed
from handlers.common import media_title, profile_url, resolve, trakt_url
from utils.embeds import brand_embed, clean, error_embed, info_embed

RANKS = [(365, "Screen Royalty"), (150, "Dedicated Cinephile"), (50, "Couch Potato"),
         (10, "Popcorn Enthusiast"), (0, "Casual Viewer")]


class Summary(NamedTuple):
    movies: int
    episodes: int
    movie_minutes: int
    episode_minutes: int
    time_complete: bool  # False when the minutes only cover the history we've saved so far
    ratings: int
    followers: int
    following: int

    @property
    def days(self) -> float:
        return round((self.movie_minutes + self.episode_minutes) / 1440, 1)


async def trakt_summary(ctx, username: str) -> Optional[Summary]:
    """Counts come from Trakt's list totals, which are always current. Trakt's /stats endpoint returns
    zeros for many accounts, so watch time falls back to the runtimes of the saved history."""
    web, db = ctx.bot.web, ctx.bot.db
    stats, movies, episodes, ratings, followers, following = await asyncio.gather(
        trakt_api.get_stats(web, username),
        trakt_api.count(web, username, "history", "movies"),
        trakt_api.count(web, username, "history", "episodes"),
        trakt_api.count(web, username, "ratings"),
        trakt_api.count(web, username, "followers"),
        trakt_api.count(web, username, "following"))
    if movies is None or episodes is None:
        return None

    saved_movies, saved_episodes, movie_minutes, episode_minutes = await db.watch_totals(username)
    complete = saved_movies >= movies and saved_episodes >= episodes
    if stats and stats.get("total_minutes"):
        movie_minutes = (stats.get("movies") or {}).get("minutes", 0)
        episode_minutes = (stats.get("episodes") or {}).get("minutes", 0)
        complete = True
    return Summary(movies, episodes, movie_minutes, episode_minutes, complete,
                   ratings or 0, followers or 0, following or 0)


def rank_for(days: float) -> str:
    return next(name for floor, name in RANKS if days > floor or floor == 0)


def hours(minutes: int, complete: bool) -> str:
    return f"{round(minutes / 60):,}{'' if complete else '+'} h"


async def card(ctx: commands.Context, source=None, member=None):
    if source == "lb":
        return await ctx.send(embed=letterboxd_off_embed())
    target = await resolve(ctx, member, "trakt")
    if not target:
        return
    async with ctx.typing():
        summary = await trakt_summary(ctx, target.username)
    if summary is None:
        return await ctx.send(embed=load_failed("trakt"))

    await ctx.send(embed=card_embed(target, summary))


def card_embed(target, s: Summary) -> discord.Embed:
    """A few short lines rather than fields, so it stays compact on phones, where fields stack."""
    plus = "" if s.time_complete else "+"
    profile = profile_url("trakt", target.username)
    embed = brand_embed(description="\n".join([
        f"**{s.days:,}{plus} days** watched · {rank_for(s.days)}",
        "",
        f"**{s.movies:,}** movie plays · {hours(s.movie_minutes, s.time_complete)}",
        f"**{s.episodes:,}** episodes · {hours(s.episode_minutes, s.time_complete)}",
        f"**{s.ratings:,}** ratings · **{s.followers:,}** followers · **{s.following:,}** following",
        "",
        f"[{clean(target.username)} on Trakt]({profile})",
    ]))
    embed.set_author(name=target.user.display_name, icon_url=target.user.display_avatar.url, url=profile)
    embed.set_thumbnail(url=target.user.display_avatar.url)
    return embed


async def versus(ctx: commands.Context, member):
    if member.id == ctx.author.id:
        return await ctx.send(embed=info_embed("Pick someone other than yourself."))
    me = await resolve(ctx, None, "trakt")
    if not me:
        return
    them = await resolve(ctx, member, "trakt")
    if not them:
        return
    async with ctx.typing():
        mine, theirs = await asyncio.gather(trakt_summary(ctx, me.username), trakt_summary(ctx, them.username))
    if mine is None or theirs is None:
        return await ctx.send(embed=load_failed("trakt"))

    def column(s: Summary) -> str:
        return (f"Movies **{s.movies:,}**\nEpisodes **{s.episodes:,}**\n"
                f"Days **{s.days:,}{'' if s.time_complete else '+'}**")

    a_name, b_name = clean(ctx.author.display_name), clean(member.display_name)
    if mine.days == theirs.days:
        verdict = "Dead even."
    else:
        leader = a_name if mine.days > theirs.days else b_name
        verdict = f"**{leader}** leads by **{abs(mine.days - theirs.days):.1f}** days."

    embed = brand_embed(title=f"{a_name} vs {b_name}", description=verdict)
    embed.add_field(name=ctx.author.display_name, value=column(mine), inline=True)
    embed.add_field(name=member.display_name, value=column(theirs), inline=True)
    await ctx.send(embed=embed)


async def board(ctx: commands.Context):
    guild = ctx.bot.get_guild(ctx.guild.id) if ctx.guild else None
    if guild is None:
        return await ctx.send(embed=info_embed("The leaderboard only works in a server the bot is in."))

    rows = [row for row in await ctx.bot.db.board_candidates() if guild.get_member(row.discord_id)]
    if not rows:
        return await ctx.send(embed=info_embed("Nobody here has linked Trakt yet. Use `.link trakt` to be first."))
    rows.sort(key=lambda r: r.movies + r.shows, reverse=True)

    lines = [f"`{index:>2}.` <@{row.discord_id}> · **{row.movies + row.shows:,}** plays "
             f"({row.movies:,} movies, {row.shows:,} episodes)"
             for index, row in enumerate(rows[:10], 1)]
    embed = brand_embed(title=f"{clean(guild.name)} leaderboard", description="\n".join(lines))
    await ctx.send(embed=embed)


async def trending(ctx: commands.Context):
    async with ctx.typing():
        items = await trakt_api.get_trending(ctx.bot.web)
    if not items:
        return await ctx.send(embed=error_embed("Couldn't load what's trending right now."))
    lines = []
    for index, entry in enumerate(items, 1):
        media = trakt_api.media_of(entry)
        if not media:
            continue
        kind, item = media
        url = trakt_url(kind, item)
        title = f"[{media_title(item)}]({url})" if url else media_title(item)
        lines.append(f"`{index}.` {title} · {kind} · {entry.get('watchers', 0):,} watching")
    await ctx.send(embed=brand_embed(title="Trending on Trakt", description="\n".join(lines)))
