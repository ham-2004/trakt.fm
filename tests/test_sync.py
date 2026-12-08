"""Background sync: catches backdated and deleted watches, and does nothing when counts already match."""
from api.http import Response
from cogs.sync import SyncCog
from tests.conftest import FakeBot


def movie(trakt_id, day, title="Film"):
    return {"id": trakt_id, "watched_at": f"2026-12-{day:02d}T12:00:00.000Z",
            "movie": {"title": title, "year": 2024, "runtime": 100}}


class TraktHistory:
    """Serves a user's history like Trakt: a total in the header, then pages of 100."""

    def __init__(self, entries):
        self.entries, self.trakt_limiter, self.page_requests = entries, None, 0

    async def request_json(self, method, url, params=None, **kwargs):
        if params["limit"] == 1:
            return Response(200, self.entries[:1], {"X-Pagination-Item-Count": str(len(self.entries))})
        self.page_requests += 1
        start = (params["page"] - 1) * params["limit"]
        return Response(200, self.entries[start:start + params["limit"]], {})


def sync_cog(db, web):
    bot = FakeBot(db)
    bot.web = web
    cog = SyncCog.__new__(SyncCog)  # Skip starting the background loops
    cog.bot, cog.backfilled = bot, set()
    return cog


async def test_backdated_watch_is_picked_up(db):
    await db.link(1, "trakt", "kizzipapi")
    await db.save_history(1, "kizzipapi", [movie(1, 7, "Baby Driver")])
    # Dune is logged afterwards but dated two days earlier, so "newer than Dec 7" would miss it
    web = TraktHistory([movie(1, 7, "Baby Driver"), movie(2, 5, "Dune: Part Two")])
    assert await sync_cog(db, web)._sync_user(1, "kizzipapi", "2026-12-07T12:00:00.000Z") == 1
    assert await db.counts("kizzipapi") == (2, 0)


async def test_watch_deleted_on_trakt_is_removed(db):
    await db.link(1, "trakt", "kizzipapi")
    await db.save_history(1, "kizzipapi", [movie(1, 7), movie(2, 5)])
    web = TraktHistory([movie(1, 7)])
    await sync_cog(db, web)._sync_user(1, "kizzipapi", "2026-12-07T12:00:00.000Z")
    assert await db.counts("kizzipapi") == (1, 0)


async def test_nothing_fetched_when_counts_match(db):
    await db.link(1, "trakt", "kizzipapi")
    await db.save_history(1, "kizzipapi", [movie(1, 7), movie(2, 5)])
    web = TraktHistory([movie(1, 7), movie(2, 5)])
    assert await sync_cog(db, web)._sync_user(1, "kizzipapi", "2026-12-07T12:00:00.000Z") == 0
    assert web.page_requests == 0


async def test_partial_read_keeps_saved_history(db):
    await db.link(1, "trakt", "kizzipapi")
    await db.save_history(1, "kizzipapi", [movie(i, 1) for i in range(1, 151)])

    class Flaky(TraktHistory):
        async def request_json(self, method, url, params=None, **kwargs):
            if params["limit"] != 1 and params["page"] == 2:
                return None  # Network drops on page 2
            return await super().request_json(method, url, params=params)

    web = Flaky([movie(i, 1) for i in range(1, 201)])
    await sync_cog(db, web)._sync_user(1, "kizzipapi", None)
    assert await db.counts("kizzipapi") == (150, 0)  # Nothing deleted on a failed read
