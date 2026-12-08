"""Accounts and data: .link, .unlink, .privacy, .forget"""
import asyncio
import logging
import secrets
import time
from typing import Optional

import discord
from discord.ext import commands

import config
from api import letterboxd_api, trakt_api
from database.database import PRIVACY_LEVELS, AlreadyLinked
from handlers.common import profile_url
from utils.embeds import brand_embed, clean, error_embed, info_embed, success_embed
from utils.validation import is_valid_letterboxd_username, is_valid_trakt_username

logger = logging.getLogger("primetime.accounts")

PRIVACY_HELP = {
    "public": "Anyone can see your watching, including people who only share DMs with the bot.",
    "server": "Only people in a server you share with the bot can see your watching.",
    "private": "Only you can see your watching. You're hidden from leaderboards.",
}

_signing_in: set[int] = set()  # Discord users with a Trakt sign-in waiting


def link_button(label: str, url: str) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(style=discord.ButtonStyle.link, label=label, url=url))
    return view


class RevealView(discord.ui.View):
    """For `.link trakt` typed in a channel: the sign-in link is personal, so only the author can
    reveal it, privately. Otherwise someone else could approve and link their Trakt to the author."""

    def __init__(self, author_id: int, embed: discord.Embed, link_view: discord.ui.View, expires_in: int):
        super().__init__(timeout=expires_in)
        self.author_id, self.embed, self.link_view = author_id, embed, link_view

    @discord.ui.button(label="Get my sign-in link", style=discord.ButtonStyle.primary)
    async def reveal(self, interaction: discord.Interaction, _):
        if interaction.user.id != self.author_id:
            return await interaction.response.send_message("This sign-in link isn't for you. Use `/link trakt`.",
                                                           ephemeral=True)
        await interaction.response.send_message(embed=self.embed, view=self.link_view, ephemeral=True)


# --- .link trakt (M1: device-code sign-in) ---

async def link_trakt(ctx: commands.Context):
    db, web, user_id = ctx.bot.db, ctx.bot.web, ctx.author.id
    if user_id in _signing_in:
        return await ctx.send(embed=info_embed("You already have a Trakt sign-in waiting. Finish that one first."),
                              ephemeral=True)
    wait = await db.claim_sync(user_id, config.RESYNC_COOLDOWN_SECONDS)
    if wait:
        return await ctx.send(embed=info_embed(
            f"You linked Trakt recently. You can link again in {int(wait // 60) + 1} minutes."), ephemeral=True)

    code = await trakt_api.request_device_code(web)
    if not code:
        await db.release_sync(user_id)
        return await ctx.send(embed=error_embed("Couldn't reach Trakt. Try again in a minute."), ephemeral=True)

    expires_in = code.get("expires_in", 600)
    expires = f"<t:{int(time.time() + expires_in)}:R>"
    sign_in = link_button("Sign in with Trakt", trakt_api.activation_url(code))
    instructions = brand_embed(
        title="Link your Trakt account",
        description=(f"Tap **Sign in with Trakt**, sign in, and approve **{config.BRAND_NAME}**. "
                     f"Your code (`{code['user_code']}`) is filled in for you.\n\n"
                     f"This message updates by itself once you've approved. The link expires {expires}."))

    # Slash: one private message that updates in place. Prefix: a public button only the author can use.
    if ctx.interaction:
        status = await ctx.send(embed=instructions, view=sign_in, ephemeral=True)
    else:
        status = await ctx.send(
            embed=info_embed(f"{ctx.author.mention}, tap the button to get your private Trakt sign-in link. "
                             f"It expires {expires}."),
            view=RevealView(user_id, instructions, sign_in, expires_in))

    async def show(embed: discord.Embed):
        try:
            await status.edit(embed=embed, view=None)
        except discord.HTTPException:
            await ctx.send(embed=embed, ephemeral=True)

    _signing_in.add(user_id)
    try:
        slug = await _wait_for_approval(web, code)
    finally:
        _signing_in.discard(user_id)

    if not slug or not is_valid_trakt_username(slug):
        await db.release_sync(user_id)
        return await show(error_embed(f"The Trakt sign-in expired or was declined. Run `{config.PREFIX}link trakt` "
                                      f"to try again.", title="Not linked"))
    try:
        await db.link(user_id, "trakt", slug)
    except AlreadyLinked:
        await db.release_sync(user_id)
        return await show(error_embed("That Trakt account is already linked to another Discord user.",
                                      title="Not linked"))

    linked = f"Linked [{clean(slug)}]({profile_url('trakt', slug)})"
    await show(success_embed(f"{linked}. Importing your recent history…", title="Trakt linked"))
    entries = await trakt_api.fetch_new_history(web, slug)
    added = await db.save_history(user_id, slug, entries)
    logger.info("First sync for %s saved %s items", user_id, added)
    await show(success_embed(f"{linked} and imported {added:,} watches. New ones sync every "
                             f"{config.SYNC_INTERVAL_MINUTES} minutes. Try `{config.PREFIX}nw`.",
                             title="Trakt linked"))


async def _wait_for_approval(web, code: dict) -> Optional[str]:
    """Polls Trakt until the user approves, declines or the code expires. Returns their slug."""
    interval = code.get("interval", 5)
    deadline = time.monotonic() + code.get("expires_in", 600)
    while time.monotonic() < deadline:
        await asyncio.sleep(interval)
        resp = await trakt_api.poll_device_token(web, code["device_code"])
        if resp is None or resp.status == 400:  # Network blip, or still waiting
            continue
        if resp.status == 429:
            interval += 1
            continue
        if resp.status != 200 or not resp.data:
            return None  # 404 invalid, 409 used, 410 expired, 418 declined
        token = resp.data.get("access_token")
        try:
            return await trakt_api.get_signed_in_slug(web, token)
        finally:
            await trakt_api.revoke_token(web, token)
    return None


# --- .link lb (M1: one-time code in a public list) ---

LETTERBOXD_CHECK_SECONDS = 30


async def link_letterboxd(ctx: commands.Context, username: Optional[str]):
    if not username:
        return await ctx.send(embed=info_embed(f"Usage: `{config.PREFIX}link lb <username>`"))
    if username.lower() == "verify":
        return await verify_letterboxd(ctx)
    if not is_valid_letterboxd_username(username):
        return await ctx.send(embed=error_embed("That isn't a valid Letterboxd username "
                                                "(letters, numbers and underscores, up to 15)."))
    db, user_id = ctx.bot.db, ctx.author.id
    async with ctx.typing():
        feed = await letterboxd_api.get_feed(ctx.bot.web, username)
    if not feed:
        return await ctx.send(embed=error_embed(f"Couldn't find a public Letterboxd profile called "
                                                f"**{clean(username)}**."))
    owner = await db.owner_of("letterboxd", feed.slug)
    if owner is not None and owner != user_id:
        return await ctx.send(embed=error_embed("That Letterboxd account is already linked to another Discord user."))

    code = f"primetime-{secrets.token_hex(3)}"
    await db.put_code(user_id, "letterboxd", feed.slug, code, config.CODE_TTL_SECONDS)
    expires = f"<t:{int(time.time() + config.CODE_TTL_SECONDS)}:R>"
    status = await ctx.send(embed=brand_embed(
        title="Link your Letterboxd account",
        description=(f"Signed in to Letterboxd as **{clean(feed.slug)}**, create a public list named\n"
                     f"## `{code}`\n"
                     f"Add any one film and save it. That's all: I'll spot it and link you automatically, "
                     f"usually within a minute or two. Delete the list afterwards.\n\n"
                     f"The code expires {expires}.")),
        view=link_button("Create list on Letterboxd", "https://letterboxd.com/list/new/"), ephemeral=True)

    async def show(embed: discord.Embed):
        try:
            await status.edit(embed=embed, view=None)
        except discord.HTTPException:
            await ctx.send(embed=embed, ephemeral=True)

    outcome = await _watch_for_code(ctx.bot, user_id, feed.slug, code)
    if outcome == "linked":
        await show(_letterboxd_linked_embed(feed.slug, code))
    elif outcome == "taken":
        await show(error_embed("That Letterboxd account is already linked to another Discord user.",
                               title="Not linked"))
    elif outcome == "expired":
        await show(error_embed(f"I didn't see a `{code}` list before the code expired. Run "
                               f"`{config.PREFIX}link lb {clean(feed.slug)}` to get a new one.", title="Not linked"))
    # "replaced": a newer code or a manual verify took over; leave this message alone


async def _watch_for_code(bot, user_id: int, username: str, code: str) -> str:
    """Checks the member's feed every 30 seconds until the code shows up in a list title."""
    deadline = time.monotonic() + config.CODE_TTL_SECONDS
    while time.monotonic() < deadline:
        await asyncio.sleep(LETTERBOXD_CHECK_SECONDS)
        if await bot.db.get_code(user_id, "letterboxd") != (username, code):
            return "replaced"
        result = await _try_letterboxd_code(bot, user_id, username, code)
        if result != "missing":
            return result
    return "expired"


async def _try_letterboxd_code(bot, user_id: int, username: str, code: str) -> str:
    """'linked', 'taken' or 'missing'."""
    feed = await letterboxd_api.get_feed(bot.web, username)
    if not feed or not letterboxd_api.feed_has_code(feed, code):
        return "missing"
    try:
        await bot.db.link(user_id, "letterboxd", feed.slug)
    except AlreadyLinked:
        return "taken"
    return "linked"


def _letterboxd_linked_embed(slug: str, code: str) -> discord.Embed:
    return success_embed(f"Linked [{clean(slug)}]({profile_url('letterboxd', slug)}). You can delete the "
                         f"`{code}` list now. Try `{config.PREFIX}watched lb`.", title="Letterboxd linked")


async def verify_letterboxd(ctx: commands.Context):
    """Manual check, for anyone who'd rather not wait for the automatic one."""
    db, user_id = ctx.bot.db, ctx.author.id
    pending = await db.get_code(user_id, "letterboxd")
    if not pending:
        return await ctx.send(embed=error_embed(f"No code waiting, or it expired. Start with "
                                                f"`{config.PREFIX}link lb <username>`."))
    username, code = pending
    async with ctx.typing():
        result = await _try_letterboxd_code(ctx.bot, user_id, username, code)
    if result == "missing":
        return await ctx.send(embed=info_embed(
            f"I can't see a list named `{code}` on **{clean(username)}**'s feed yet. If you just made it, "
            f"give Letterboxd a minute; I'm also checking automatically."))
    if result == "taken":
        return await ctx.send(embed=error_embed("That Letterboxd account is already linked to another Discord user."))
    await ctx.send(embed=_letterboxd_linked_embed(username, code))


async def link(ctx: commands.Context, service: str, username: Optional[str] = None):
    if service == "trakt":
        await link_trakt(ctx)
    else:
        await link_letterboxd(ctx, username)


# --- .unlink, .privacy, .forget (M4, M6) ---

async def unlink(ctx: commands.Context, source: Optional[str] = None):
    services = {"trakt": ["trakt"], "lb": ["letterboxd"]}.get(source, ["trakt", "letterboxd"])
    removed = []
    for service in services:
        username = await ctx.bot.db.unlink(ctx.author.id, service)
        if username:
            removed.append(f"{'Letterboxd' if service == 'letterboxd' else 'Trakt'} (**{clean(username)}**)")
    if not removed:
        return await ctx.send(embed=info_embed("Nothing to unlink."))
    await ctx.send(embed=success_embed(f"Unlinked {' and '.join(removed)} and deleted the saved history.",
                                       title="Unlinked"))


async def privacy(ctx: commands.Context, level: Optional[str] = None):
    if level is None:
        links = await ctx.bot.db.get_links(ctx.author.id)
        current = links.privacy if links else "server"
        options = "\n".join(f"`{config.PREFIX}privacy {name}` · {text}" for name, text in PRIVACY_HELP.items())
        return await ctx.send(embed=info_embed(f"Yours is **{current}**. {PRIVACY_HELP[current]}\n\n{options}",
                                               title="Privacy"), ephemeral=True)
    if level not in PRIVACY_LEVELS:
        return await ctx.send(embed=error_embed("Choose `public`, `server` or `private`."))
    await ctx.bot.db.set_privacy(ctx.author.id, level)
    await ctx.send(embed=success_embed(f"Privacy set to **{level}**. {PRIVACY_HELP[level]}", title="Privacy"),
                   ephemeral=True)


class ForgetView(discord.ui.View):
    def __init__(self, author_id: int):
        super().__init__(timeout=60)
        self.author_id = author_id
        self.confirmed = False

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("This button isn't for you.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Delete everything", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, _):
        await interaction.client.db.forget(self.author_id)
        self.confirmed = True
        self.stop()
        await interaction.response.edit_message(
            embed=success_embed("Everything the bot held on you is gone: links, history, privacy setting and "
                                "pending codes.", title="Forgotten"), view=None)

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, _):
        self.stop()
        await interaction.response.edit_message(embed=info_embed("Nothing was deleted."), view=None)


async def forget(ctx: commands.Context):
    await ctx.send(embed=brand_embed(
        title="Delete all your data?",
        description="This removes your linked accounts, saved watch history, privacy setting and any pending "
                    "codes. It can't be undone."), view=ForgetView(ctx.author.id), ephemeral=True)
