"""M2: usernames are validated before they reach a URL, and outside text is escaped in embeds."""
import pytest

from api import letterboxd_api, trakt_api
from utils.embeds import clean
from utils.validation import is_valid_letterboxd_username, is_valid_trakt_username

HOSTILE = ["foo/watchlist", "../movies", "x?page=1", "a)](https://evil.example)", "sean\n", "sean ", "",
           "a" * 41, "名前", "%2e%2e", None, 123]


@pytest.mark.parametrize("value", HOSTILE)
def test_hostile_trakt_usernames_rejected(value):
    assert not is_valid_trakt_username(value)


@pytest.mark.parametrize("value", HOSTILE + ["ham-2004", "a" * 16])
def test_hostile_letterboxd_usernames_rejected(value):
    assert not is_valid_letterboxd_username(value)


@pytest.mark.parametrize("value", ["sean", "ham-2004", "A_b-9", "a" * 40])
def test_good_trakt_usernames(value):
    assert is_valid_trakt_username(value)


@pytest.mark.parametrize("value", ["dave", "Dave_1", "a" * 15])
def test_good_letterboxd_usernames(value):
    assert is_valid_letterboxd_username(value)


@pytest.mark.parametrize("value", ["foo/watchlist", "../movies", "x?page=1"])
def test_trakt_urls_refuse_bad_usernames(value):
    with pytest.raises(ValueError):
        trakt_api._user_url(value)


async def test_letterboxd_feed_refuses_bad_usernames():
    with pytest.raises(ValueError):
        await letterboxd_api.get_feed(None, "../admin")


def test_embed_text_cannot_inject_links_or_pings():
    cleaned = clean("[click](https://evil.example) a)](https://evil.example) **bold** @everyone")
    assert "[" not in cleaned.replace("\\[", "")
    assert "]" not in cleaned.replace("\\]", "")
    assert "https://" not in cleaned
    assert "**" not in cleaned.replace("\\*", "")
    assert "@everyone" not in cleaned


def test_user_requests_dodge_trakts_hour_long_cache():
    params = trakt_api.fresh_params("https://api.trakt.tv/users/sean/history/movies", {"page": 1, "limit": 20})
    assert params["page"] == 1 and isinstance(params["fresh"], int)
    assert "fresh" not in trakt_api.fresh_params("https://api.trakt.tv/movies/trending", {"limit": 5})
