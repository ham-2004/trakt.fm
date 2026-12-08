"""Numbers: .card, .vs, .board, .trending"""
from discord.ext import commands

from api import trakt_api
from handlers.activity import letterboxd_off_embed, load_failed
from handlers.common import media_title, profile_url, resolve, set_author, trakt_url
from utils.embeds import brand_embed, clean, error_embed, info_embed

RANKS = [(365, "Screen Royalty"), (150, "Dedicated Cinephile"), (50, "Couch Potato"),
         (10, "Popcorn Enthusiast"), (0, "Casual Viewer")]


def watch_days(stats: dict) -> float:
    minutes = (stats.get("movies") or {}).get("minutes", 0) + (stats.get("episodes") or {}).get("minutes", 0)
    return round(minutes / 1440, 1)


def rank_for(days: float) -> str:
    return next(name for floor, name in RANKS if days > floor or floor == 0)


async def card(ctx: commands.Context, source=None, member=None):
    if source == "lb":
        return await ctx.send(embed=letterboxd_off_embed())
    target = await resolve(ctx, member, "trakt")
    if not target:
        return
    async with ctx.typing():
        stats = await trakt_api.get_stats(ctx.bot.web, target.username)
        if stats is None:
            return await ctx.send(embed=load_failed("trakt"))
        movies, episodes = await ctx.bot.db.counts(target.username)

    days = watch_days(stats)
    movie_hours = round((stats.get("movies") or {}).get("minutes", 0) / 60)
    episode_hours = round((stats.get("episodes") or {}).get("minutes", 0) / 60)
    network = stats.get("network") or {}

    embed = brand_embed(description=f"🏆 **{rank_for(days)}** · {days:,} days watched")
    set_author(embed, "Stats", target.user, profile_url("trakt", target.username))
    embed.set_thumbnail(url=target.user.display_avatar.url)
    embed.add_field(name="Library", value=(f"🎬 {movies:,} movies · {movie_hours:,} h\n"
                                           f"📺 {episodes:,} episodes · {episode_hours:,} h"), inline=False)
    embed.add_field(name="On Trakt", value=(f"⭐ {(stats.get('ratings') or {}).get('total', 0):,} ratings · "
                                            f"👥 {network.get('followers', 0):,} followers · "
                                            f"{network.get('following', 0):,} following"), inline=False)
    await ctx.send(embed=embed)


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
        mine = await trakt_api.get_stats(ctx.bot.web, me.username)
        theirs = await trakt_api.get_stats(ctx.bot.web, them.username)
    if mine is None or theirs is None:
        return await ctx.send(embed=load_failed("trakt"))

    def column(stats):
        return (f"🎬 {(stats.get('movies') or {}).get('watched', 0):,} movies\n"
                f"📺 {(stats.get('shows') or {}).get('watched', 0):,} shows\n"
                f"🎞️ {(stats.get('episodes') or {}).get('watched', 0):,} episodes\n"
                f"⌛ {watch_days(stats):,} days")

    a, b = watch_days(mine), watch_days(theirs)
    a_name, b_name = clean(ctx.author.display_name), clean(member.display_name)
    if a == b:
        verdict = "🤝 Dead even."
    else:
        leader = a_name if a > b else b_name
        verdict = f"👑 **{leader}** leads by **{abs(a - b):.1f}** days."

    embed = brand_embed(title="⚔️ Watch-off", description=verdict)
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

    medals = ["🥇", "🥈", "🥉"]
    lines = []
    for index, row in enumerate(rows[:10]):
        place = medals[index] if index < 3 else f"`{index + 1}.`"
        lines.append(f"{place} <@{row.discord_id}> · **{row.movies + row.shows:,}** "
                     f"(🎬 {row.movies:,} · 📺 {row.shows:,})")
    embed = brand_embed(title=f"🏆 {clean(guild.name)} leaderboard", description="\n".join(lines))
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
        lines.append(f"`{index}.` {'🎬' if kind == 'movie' else '📺'} {title} · {entry.get('watchers', 0):,} watching")
    await ctx.send(embed=brand_embed(title="🔥 Trending on Trakt", description="\n".join(lines)))
