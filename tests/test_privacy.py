"""M4: who can see whose data, and M3: the leaderboard only lists this server's opted-in members."""
import pytest

from handlers import stats
from handlers.common import resolve
from tests.conftest import FakeBot, FakeCtx, FakeGuild, fake_user
from utils.privacy import can_view

ALICE, BOB, STRANGER = 1, 2, 3


@pytest.fixture
def bot(db):
    # Alice and Bob share a server; the stranger only user-installed the bot.
    return FakeBot(db, [FakeGuild(100, [ALICE, BOB])])


@pytest.mark.parametrize("privacy,viewer,allowed", [
    ("public", STRANGER, True),
    ("server", BOB, True),
    ("server", STRANGER, False),
    ("private", BOB, False),
    ("private", ALICE, True),
])
def test_can_view(bot, privacy, viewer, allowed):
    assert can_view(bot, viewer, ALICE, privacy) is allowed


async def test_stranger_in_dm_cannot_see_server_user(bot, db):
    await db.link(ALICE, "trakt", "alice")
    ctx = FakeCtx(bot, fake_user(STRANGER))
    assert await resolve(ctx, fake_user(ALICE, "Alice")) is None
    assert ctx.sent[0].description == "Alice hasn't shared their watching."


async def test_server_member_can_see_server_user(bot, db):
    await db.link(ALICE, "trakt", "alice")
    target = await resolve(FakeCtx(bot, fake_user(BOB)), fake_user(ALICE))
    assert target.username == "alice"


async def test_private_and_unlinked_look_the_same(bot, db):
    await db.link(ALICE, "trakt", "alice")
    await db.set_privacy(ALICE, "private")
    private_ctx, unlinked_ctx = FakeCtx(bot, fake_user(BOB)), FakeCtx(bot, fake_user(BOB))
    await resolve(private_ctx, fake_user(ALICE, "Maria"))
    await resolve(unlinked_ctx, fake_user(STRANGER, "Maria"))
    assert private_ctx.sent[0].to_dict() == unlinked_ctx.sent[0].to_dict()


async def test_letterboxd_used_when_it_is_the_only_link(bot, db):
    await db.link(ALICE, "letterboxd", "alice_lb")
    target = await resolve(FakeCtx(bot, fake_user(ALICE)), None)
    assert (target.service, target.username) == ("letterboxd", "alice_lb")


async def test_board_lists_only_this_servers_opted_in_members(db):
    server_a = FakeGuild(100, [ALICE, BOB])
    server_b = FakeGuild(200, [STRANGER])
    bot = FakeBot(db, [server_a, server_b])
    await db.link(ALICE, "trakt", "alice")
    await db.link(BOB, "trakt", "bob")
    await db.link(STRANGER, "trakt", "stranger")
    await db.set_privacy(BOB, "private")

    ctx = FakeCtx(bot, fake_user(ALICE), guild=server_a)
    await stats.board(ctx)
    text = ctx.sent[0].description
    assert f"<@{ALICE}>" in text
    assert f"<@{BOB}>" not in text          # private
    assert f"<@{STRANGER}>" not in text     # other server


async def test_board_refuses_dms(db):
    ctx = FakeCtx(FakeBot(db), fake_user(ALICE))
    await stats.board(ctx)
    assert "only works in a server" in ctx.sent[0].description
