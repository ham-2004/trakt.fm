"""What people watch: .nw, .watched, .grid, .wl, .pick"""
import asyncio
import math
import random
from datetime import datetime, timezone
from typing import Optional

import discord
from discord.ext import commands

import config
from api import letterboxd_api, trakt_api
from api.tmdb_api import grid_size
from handlers.common import (Target, discord_time, letterboxd_link, letterboxd_poster, media_title, plain_title,
                             profile_url, resolve, set_author, trakt_poster, trakt_url)
from utils.embeds import brand_embed, clean, error_embed, info_embed
from utils.image_grid import build_grid

LETTERBOXD_OFF = ("Letterboxd watchlists and stats cards are turned off for now: they need scraping, "
                  "which Letterboxd doesn't allow. Diary commands like `{p}watched lb` and `{p}grid lb` still work.")


def letterboxd_off_embed() -> discord.Embed:
    return info_embed(LETTERBOXD_OFF.format(p=config.PREFIX))


def load_failed(service: str) -> discord.Embed:
    name = "Letterboxd" if service == "letterboxd" else "Trakt"
    return error_embed(f"Couldn't load data from {name} right now. If the profile is private there, "
                       f"make it public or try again later.")


# --- .nw and .watched ---

async def now_watching(ctx: commands.Context, member=None):
    target = await resolve(ctx, member)
    if not target:
        return
    async with ctx.typing():
        if target.service == "trakt":
            playing = await trakt_api.get_watching(ctx.bot.web, target.username)
            if playing:
                return await ctx.send(embed=await _playing_embed(ctx, target, playing))
        embed = await _last_watch_embed(ctx, target, "Last watched")
    await ctx.send(embed=embed)


async def watched(ctx: commands.Context, source=None, member=None):
    target = await resolve(ctx, member, source)
    if not target:
        return
    async with ctx.typing():
        embed = await _last_watch_embed(ctx, target, "Last watched")
    await ctx.send(embed=embed)


async def _playing_embed(ctx, target: Target, playing: dict) -> discord.Embed:
    web = ctx.bot.web
    embed = brand_embed()
    set_author(embed, "Now watching", target.user, profile_url("trakt", target.username))
    lines = []
    if playing.get("type") == "episode" and isinstance(playing.get("show"), dict):
        show, episode = playing["show"], playing.get("episode") or {}
        embed.title, embed.url = media_title(show), trakt_url("show", show)
        lines.append(f"**S{episode.get('season', 0):02}E{episode.get('number', 0):02}** · "
                     f"*{clean(episode.get('title') or 'Unknown episode')}*")
        poster = await trakt_poster(web, "show", show)
    else:
        movie = playing.get("movie") or {}
        embed.title, embed.url = media_title(movie), trakt_url("movie", movie)
        poster = await trakt_poster(web, "movie", movie)

    progress = _progress_bar(playing.get("started_at"), playing.get("expires_at"))
    if progress:
        lines.append(progress)
    embed.description = "\n".join(lines) or None
    if poster:
        embed.set_thumbnail(url=poster)
    return embed


def _progress_bar(started_at, expires_at) -> Optional[str]:
    start, end = trakt_api.parse_time(started_at), trakt_api.parse_time(expires_at)
    if not start or not end or end <= start:
        return None
    total = (end - start).total_seconds()
    elapsed = min(max((datetime.now(timezone.utc) - start).total_seconds(), 0), total)
    filled = int(elapsed / total * 14)

    def clock(secs):
        h, rest = divmod(int(secs), 3600)
        m, s = divmod(rest, 60)
        return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"

    return f"`{clock(elapsed)}` {'▰' * filled}{'▱' * (14 - filled)} `{clock(total)}`"


async def _last_watch_embed(ctx, target: Target, heading: str) -> discord.Embed:
    if target.service == "letterboxd":
        return await _last_letterboxd_embed(ctx, target, heading)

    web = ctx.bot.web
    history = await trakt_api.get_history(web, target.username, limit=50)
    if history is None:
        return load_failed("trakt")
    entries = trakt_api.usable_entries(history)
    if not entries:
        return info_embed(f"Nothing watched yet on [Trakt]({profile_url('trakt', target.username)}).")

    entry = entries[0]
    kind, item = trakt_api.media_of(entry)
    when = trakt_api.parse_time(entry["watched_at"])
    embed = brand_embed(title=media_title(item), url=trakt_url(kind, item))
    set_author(embed, heading, target.user, profile_url("trakt", target.username))

    if kind == "show":
        episode = entry.get("episode") or {}
        embed.description = (f"**S{episode.get('season', 0):02}E{episode.get('number', 0):02}** · "
                             f"*{clean(episode.get('title') or 'Unknown episode')}*\nWatched {discord_time(when)}")
        today = datetime.now(timezone.utc).date()
        binge = sum(1 for e in entries if "episode" in e and trakt_api.parse_time(e["watched_at"]).date() == today)
        if binge > 1:
            embed.set_footer(text=f"{binge} episodes today • {config.BRAND_FOOTER}")
    else:
        embed.description = f"Watched {discord_time(when)}"

    poster = await trakt_poster(web, kind, item)
    if poster:
        embed.set_thumbnail(url=poster)
    return embed


async def _last_letterboxd_embed(ctx, target: Target, heading: str) -> discord.Embed:
    feed = await letterboxd_api.get_feed(ctx.bot.web, target.username)
    if feed is None:
        return load_failed("letterboxd")
    if not feed.diary:
        return info_embed(f"No diary entries yet on [Letterboxd]({profile_url('letterboxd', target.username)}).")

    entry = feed.diary[0]
    embed = brand_embed(title=media_title(entry), url=letterboxd_link(entry.get("link")))
    set_author(embed, heading, target.user, profile_url("letterboxd", target.username))
    lines = []
    stars = letterboxd_api.format_stars(entry.get("rating"))
    if stars:
        lines.append(stars)
    when = trakt_api.parse_time(f"{entry['watched_date']}T00:00:00+00:00")
    lines.append(f"Watched {discord_time(when, 'D')}" + (" · rewatch" if entry.get("rewatch") else ""))
    embed.description = "\n".join(lines)
    poster = await letterboxd_poster(ctx.bot.web, entry)
    if poster:
        embed.set_thumbnail(url=poster)
    return embed


# --- .grid ---

async def grid(ctx: commands.Context, kind=None, member=None):
    """kind: 'movies', 'shows', 'lb' or None (movies, or Letterboxd if that's all they have)."""
    source = "lb" if kind == "lb" else ("trakt" if kind in ("movies", "shows") else None)
    target = await resolve(ctx, member, source)
    if not target:
        return
    web = ctx.bot.web
    async with ctx.typing():
        if target.service == "letterboxd":
            feed = await letterboxd_api.get_feed(web, target.username)
            if feed is None:
                return await ctx.send(embed=load_failed("letterboxd"))
            entries = feed.diary[:6]
            urls = await asyncio.gather(*(letterboxd_poster(web, e) for e in entries))
            items = list(zip(urls, map(plain_title, entries)))
            heading, footer = "Latest on Letterboxd", f"Latest {len(items)} diary entries"
        else:
            shows = kind == "shows"
            history, movies, episodes = await asyncio.gather(
                trakt_api.get_history(web, target.username, "shows" if shows else "movies",
                                      limit=100 if shows else 20, full=False),
                trakt_api.count(web, target.username, "history", "movies"),
                trakt_api.count(web, target.username, "history", "episodes"))
            if history is None:
                return await ctx.send(embed=load_failed("trakt"))
            picked, seen = [], set()
            for entry in trakt_api.usable_entries(history):
                media_kind, item = trakt_api.media_of(entry)
                key = (item.get("ids") or {}).get("trakt") or item.get("title")
                if key in seen:
                    continue
                seen.add(key)
                picked.append((media_kind, item))
                if len(picked) == 6:
                    break
            urls = await asyncio.gather(*(trakt_poster(web, k, item) for k, item in picked))
            items = [(grid_size(url), plain_title(item)) for url, (_, item) in zip(urls, picked)]
            heading = "Latest shows" if shows else "Latest movies"
            footer = f"{movies or 0:,} movie plays · {episodes or 0:,} episodes"

        if not items:
            return await ctx.send(embed=info_embed("Nothing to show yet."))
        image = await build_grid(web, items)

    embed = brand_embed()
    set_author(embed, heading, target.user, profile_url(target.service, target.username))
    embed.set_image(url="attachment://grid.webp")
    embed.set_footer(text=f"{footer} • {config.BRAND_FOOTER}")
    await ctx.send(embed=embed, file=discord.File(image, filename="grid.webp"))


# --- .wl ---

class WatchlistView(discord.ui.View):
    PER_PAGE = 10

    def __init__(self, ctx, target: Target, watchlist: list):
        super().__init__(timeout=180)
        self.ctx, self.target, self.watchlist = ctx, target, watchlist
        self.page, self.single = 0, False
        self.message: Optional[discord.Message] = None

    @property
    def per_page(self):
        return 1 if self.single else self.PER_PAGE

    @property
    def pages(self):
        return max(1, math.ceil(len(self.watchlist) / self.per_page))

    async def render(self) -> discord.Embed:
        url = profile_url("trakt", self.target.username) + "/watchlist"
        start = self.page * self.per_page
        current = self.watchlist[start:start + self.per_page]
        if self.single:
            kind, item = current[0]
            embed = brand_embed(title=media_title(item), url=trakt_url(kind, item))
            poster = await trakt_poster(self.ctx.bot.web, kind, item)
            if poster:
                embed.set_image(url=poster)
        else:
            embed = brand_embed(description="\n".join(
                f"{media_title(item)} · {kind}" for kind, item in current))
        set_author(embed, "Watchlist", self.target.user, url)
        embed.set_footer(text=f"{'Item' if self.single else 'Page'} {self.page + 1} of {self.pages} · "
                              f"{len(self.watchlist)} titles • {config.BRAND_FOOTER}")
        return embed

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.ctx.author.id:
            await interaction.response.send_message("Only the person who asked can turn these pages.", ephemeral=True)
            return False
        return True

    async def _show(self, interaction: discord.Interaction):
        await interaction.response.edit_message(embed=await self.render(), view=self)

    @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary)
    async def previous(self, interaction: discord.Interaction, _):
        self.page = (self.page - 1) % self.pages
        await self._show(interaction)

    @discord.ui.button(label="▶", style=discord.ButtonStyle.secondary)
    async def next(self, interaction: discord.Interaction, _):
        self.page = (self.page + 1) % self.pages
        await self._show(interaction)

    @discord.ui.button(label="Posters", style=discord.ButtonStyle.primary)
    async def toggle(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.single = not self.single
        self.page = 0
        button.label = "List" if self.single else "Posters"
        await self._show(interaction)

    async def on_timeout(self):
        for child in self.children:
            child.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


async def watchlist(ctx: commands.Context, source=None, member=None):
    if source == "lb":
        return await ctx.send(embed=letterboxd_off_embed())
    target = await resolve(ctx, member, "trakt")
    if not target:
        return
    async with ctx.typing():
        data = await trakt_api.get_watchlist(ctx.bot.web, target.username)
        if data is None:
            return await ctx.send(embed=load_failed("trakt"))
        items = [m for m in map(trakt_api.media_of, data) if m]
        if not items:
            return await ctx.send(embed=info_embed("The watchlist is empty."))
        view = WatchlistView(ctx, target, items)
        embed = await view.render()
    view.message = await ctx.send(embed=embed, view=view)


# --- .pick ---

async def pick(ctx: commands.Context, member=None):
    target = await resolve(ctx, member, "trakt")
    if not target:
        return
    async with ctx.typing():
        data = await trakt_api.get_watchlist(ctx.bot.web, target.username)
        if data is None:
            return await ctx.send(embed=load_failed("trakt"))
        items = [m for m in map(trakt_api.media_of, data) if m]
        if not items:
            return await ctx.send(embed=info_embed("The watchlist is empty, so there's nothing to pick from."))
        kind, item = random.choice(items)
        embed = brand_embed(title=media_title(item), url=trakt_url(kind, item),
                            description=f"Picked at random from {len(items):,} titles on the watchlist.")
        set_author(embed, "Tonight's pick", target.user, profile_url("trakt", target.username) + "/watchlist")
        poster = await trakt_poster(ctx.bot.web, kind, item)
        if poster:
            embed.set_image(url=poster)
    await ctx.send(embed=embed)
