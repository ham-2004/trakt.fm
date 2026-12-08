"""M7: inputs that used to crash the old code now degrade gracefully."""
from io import BytesIO

from PIL import Image

import config
from api import trakt_api
from api.http import Response
from utils.image_grid import open_poster, render_grid


def png(width, height, mode="RGB"):
    buffer = BytesIO()
    Image.new(mode, (width, height)).save(buffer, format="PNG")
    return buffer.getvalue()


# image_grid.py:104-109 — a failed download left `img` undefined or reused the previous poster.

def test_grid_survives_missing_broken_and_huge_posters():
    good = png(400, 600)
    bomb = png(6000, 6000, "1")  # 36M pixels, over the 25M limit
    posters = [(good, "Good"), (None, "Failed download"), (b"not an image", "Garbage"), (bomb, "Bomb")]
    result = Image.open(render_grid(posters))
    assert result.format == "WEBP"
    assert result.size == (600, 600)


def test_oversized_and_broken_images_fall_back():
    assert open_poster(png(6000, 6000, "1")) is None
    assert open_poster(b"\x89PNG broken") is None
    assert open_poster(None) is None
    assert open_poster(png(400, 600)).size == (200, 300)


def test_pillow_pixel_limit_is_set():
    assert Image.MAX_IMAGE_PIXELS == config.MAX_IMAGE_PIXELS


# recent.py:101 — fromisoformat('') crashed on a missing watched_at.
# recent.py:44  — `item` was None for unexpected entry types.

def test_usable_entries_skips_bad_history():
    history = [
        {"movie": {"title": "No date"}},
        {"movie": {"title": "Empty date"}, "watched_at": ""},
        {"movie": {"title": "Bad date"}, "watched_at": "yesterday"},
        {"person": {"name": "Unknown type"}, "watched_at": "2026-01-01T00:00:00Z"},
        "not even a dict",
        {"show": {"title": "Good show"}, "episode": {}, "watched_at": "2026-01-02T00:00:00.000Z"},
    ]
    entries = trakt_api.usable_entries(history)
    assert [trakt_api.media_of(e)[1]["title"] for e in entries] == ["Good show"]
    assert trakt_api.usable_entries(None) == []


# get_full_history — a network error mid-way crashed and lost everything fetched so far.

class FlakyWeb:
    """Page 1 works, page 2 fails like a dropped connection."""

    def __init__(self):
        self.trakt_limiter = None
        self.calls = 0

    async def request_json(self, method, url, **kwargs):
        self.calls += 1
        if kwargs["params"]["page"] == 1:
            return Response(200, [{"id": i, "watched_at": "2026-01-01T00:00:00Z", "movie": {}} for i in range(100)])
        return None


async def test_history_sync_keeps_partial_results_on_network_error():
    web = FlakyWeb()
    entries = await trakt_api.fetch_new_history(web, "sean")
    assert len(entries) == 100
    assert web.calls == 2


async def test_first_sync_is_capped():
    class EndlessWeb(FlakyWeb):
        async def request_json(self, method, url, **kwargs):
            self.calls += 1
            return Response(200, [{"id": 1}] * config.SYNC_PAGE_SIZE)

    web = EndlessWeb()
    await trakt_api.fetch_new_history(web, "sean")
    assert web.calls == config.FIRST_SYNC_MAX_PAGES
