"""The stats card uses Trakt's list totals, and falls back to saved runtimes when /stats is all zeros."""
import re
from types import SimpleNamespace

from api.http import Response
from handlers import stats
from tests.conftest import FakeBot, FakeCtx, fake_user

ZERO_STATS = {"movies": {"minutes": 0}, "episodes": {"minutes": 0}, "total_minutes": 0}
REAL_STATS = {"movies": {"minutes": 6000}, "episodes": {"minutes": 3000}, "total_minutes": 9000}
TOTALS = {"history/movies": 2, "history/episodes": 1, "ratings": 67, "followers": 6, "following": 5}


class TraktWeb:
    def __init__(self, stats_body):
        self.stats_body, self.trakt_limiter = stats_body, None

    async def request_json(self, method, url, **kwargs):
        if url.endswith("/stats"):
            return Response(200, self.stats_body)
        path = url.split("/users/kizzipapi/")[1]
        return Response(200, [{}], {"X-Pagination-Item-Count": str(TOTALS[path])})


def history():
    return [
        {"id": 1, "watched_at": "2026-01-01T00:00:00Z", "movie": {"title": "A", "runtime": 120}},
        {"id": 2, "watched_at": "2026-01-02T00:00:00Z", "movie": {"title": "B", "runtime": 100}},
        {"id": 3, "watched_at": "2026-01-03T00:00:00Z", "show": {"title": "S"},
         "episode": {"season": 1, "number": 1, "runtime": 60}},
    ]


async def summary_for(db, stats_body):
    await db.link(1, "trakt", "kizzipapi")
    await db.save_history(1, "kizzipapi", history())
    bot = FakeBot(db)
    bot.web = TraktWeb(stats_body)
    return await stats.trakt_summary(FakeCtx(bot, fake_user(1)), "kizzipapi")


async def test_counts_come_from_trakt_totals(db):
    s = await summary_for(db, ZERO_STATS)
    assert (s.movies, s.episodes, s.ratings, s.followers, s.following) == (2, 1, 67, 6, 5)


async def test_zero_stats_fall_back_to_saved_runtimes(db):
    s = await summary_for(db, ZERO_STATS)
    assert (s.movie_minutes, s.episode_minutes, s.time_complete) == (220, 60, True)


async def test_real_stats_are_used_when_trakt_has_them(db):
    s = await summary_for(db, REAL_STATS)
    assert (s.movie_minutes, s.episode_minutes) == (6000, 3000)


async def test_runtimes_are_filled_in_for_rows_saved_without_them(db):
    await db.link(1, "trakt", "kizzipapi")
    old = [dict(e, movie={"title": "A"}) if "movie" in e else e for e in history()[:1]]
    await db.save_history(1, "kizzipapi", old)
    assert await db.missing_runtimes("kizzipapi") == 1
    assert await db.save_history(1, "kizzipapi", history()[:1]) == 0  # Not counted as new
    assert await db.missing_runtimes("kizzipapi") == 0
    assert (await db.watch_totals("kizzipapi"))[2] == 120


def test_card_text_has_no_emojis():
    s = stats.Summary(150, 1030, 14700, 41400, True, 67, 6, 6)
    text = f"{s.days} {stats.rank_for(s.days)} {stats.hours(s.movie_minutes, True)}"
    assert not re.search("[\U0001F300-\U0001FAFF☀-➿]", text)
    assert stats.hours(90, False) == "2+ h"


def test_card_is_compact_text_not_fields():
    target = SimpleNamespace(username="kizzipapi", user=fake_user(1, "globglogabgalab"))
    embed = stats.card_embed(target, stats.Summary(153, 1030, 19560, 40800, True, 67, 6, 6))
    assert embed.fields == []
    lines = embed.description.split("\n")
    assert lines[0] == "**41.9 days** watched · Popcorn Enthusiast"
    assert "**153** movie plays · 326 h" in lines
    assert "**67** ratings · **6** followers · **6** following" in lines
