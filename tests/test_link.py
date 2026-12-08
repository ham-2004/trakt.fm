"""The Trakt sign-in link: code prefilled, and only the person who asked can reveal it."""
from types import SimpleNamespace

from api import trakt_api
from handlers.accounts import RevealView, link_button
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
