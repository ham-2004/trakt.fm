"""Linking: the Trakt link has the code prefilled and only its owner can reveal it; the Letterboxd
code is picked up automatically."""
from types import SimpleNamespace

import config
from api import letterboxd_api, trakt_api
from handlers import accounts
from handlers.accounts import RevealView, link_button
from tests.conftest import FakeBot
from utils.embeds import brand_embed


def test_activation_url_prefills_the_code():
    code = {"verification_url": "https://auth.trakt.tv/activate", "user_code": "FY5DR48F"}
    assert trakt_api.activation_url(code) == "https://auth.trakt.tv/activate?user_code=FY5DR48F"


def test_activation_url_encodes_the_code():
    code = {"verification_url": "https://auth.trakt.tv/activate", "user_code": "A&B=C"}
    assert trakt_api.activation_url(code).endswith("?user_code=A%26B%3DC")


class FakeResponse:
    def __init__(self):
        self.sent = None

    async def send_message(self, content=None, **kwargs):
        self.sent = SimpleNamespace(content=content, **kwargs)


async def press(view, user_id):
    interaction = SimpleNamespace(user=SimpleNamespace(id=user_id), response=FakeResponse())
    await view.reveal.callback(interaction)
    return interaction.response.sent


async def test_only_the_author_can_reveal_the_link():
    link = link_button("Sign in with Trakt", "https://auth.trakt.tv/activate?user_code=X")
    view = RevealView(author_id=1, embed=brand_embed(title="Link"), link_view=link, expires_in=600)

    stranger = await press(view, 2)
    assert stranger.ephemeral and stranger.content and "isn't for you" in stranger.content
    assert getattr(stranger, "view", None) is None

    author = await press(view, 1)
    assert author.ephemeral and author.view is link


# --- Letterboxd: the bot spots the code by itself ---


def feed_with(*list_titles):
    return letterboxd_api.Feed("dave", [], [f"{t}\n" for t in list_titles])


async def watch(db, monkeypatch, feeds, ttl=5):
    """Runs the watcher with the given sequence of feeds, one per check."""
    monkeypatch.setattr(accounts, "LETTERBOXD_CHECK_SECONDS", 0)
    monkeypatch.setattr(config, "CODE_TTL_SECONDS", ttl)
    calls = iter(feeds)

    async def fake_feed(web, username):
        return next(calls, feeds[-1])

    monkeypatch.setattr(letterboxd_api, "get_feed", fake_feed)
    await db.put_code(1, "letterboxd", "dave", "primetime-abc123", 900)
    return await accounts._watch_for_code(FakeBot(db), 1, "dave", "primetime-abc123")


async def test_links_once_the_list_appears(db, monkeypatch):
    assert await watch(db, monkeypatch, [feed_with(), feed_with("Other list"), feed_with("primetime-abc123")]) == "linked"
    assert (await db.get_links(1)).letterboxd == "dave"
    assert await db.get_code(1, "letterboxd") is None


async def test_someone_elses_account_is_refused(db, monkeypatch):
    await db.link(2, "letterboxd", "dave")
    assert await watch(db, monkeypatch, [feed_with("primetime-abc123")]) == "taken"
    assert await db.get_links(1) is None or (await db.get_links(1)).letterboxd is None


async def test_gives_up_when_the_code_expires(db, monkeypatch):
    assert await watch(db, monkeypatch, [feed_with()], ttl=0.05) == "expired"


async def test_stops_when_a_newer_code_replaces_it(db, monkeypatch):
    async def replace_then_feed(web, username):
        await db.put_code(1, "letterboxd", "dave", "primetime-zzz999", 900)
        return feed_with()

    monkeypatch.setattr(accounts, "LETTERBOXD_CHECK_SECONDS", 0)
    monkeypatch.setattr(letterboxd_api, "get_feed", replace_then_feed)
    await db.put_code(1, "letterboxd", "dave", "primetime-abc123", 900)
    assert await accounts._watch_for_code(FakeBot(db), 1, "dave", "primetime-abc123") == "replaced"
