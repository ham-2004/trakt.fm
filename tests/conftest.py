import os
import sys
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database.database import Database  # noqa: E402


@pytest.fixture
async def db(tmp_path):
    database = Database(str(tmp_path / "test.db"))
    await database.connect()
    yield database
    await database.close()


class FakeGuild:
    def __init__(self, guild_id, member_ids, name="Test server"):
        self.id, self.name, self.member_ids = guild_id, name, set(member_ids)

    def get_member(self, user_id):
        return SimpleNamespace(id=user_id) if user_id in self.member_ids else None


class FakeBot:
    def __init__(self, db, guilds=()):
        self.db, self.guilds, self.web = db, list(guilds), None

    def get_guild(self, guild_id):
        return next((g for g in self.guilds if g.id == guild_id), None)


def fake_user(user_id, name=None):
    return SimpleNamespace(id=user_id, display_name=name or f"user{user_id}",
                           display_avatar=SimpleNamespace(url="https://cdn.discordapp.com/x.png"))


class FakeCtx:
    """Just enough of commands.Context for the handlers."""

    def __init__(self, bot, author, guild=None):
        self.bot, self.author, self.guild, self.prefix = bot, author, guild, "."
        self.sent = []

    async def send(self, content=None, **kwargs):
        self.sent.append(kwargs.get("embed"))

    @asynccontextmanager
    async def _typing(self):
        yield

    def typing(self):
        return self._typing()
