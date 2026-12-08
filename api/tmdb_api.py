"""TMDB posters. The v4 read token goes in a header, never in a URL (S5)."""
import logging
from collections import OrderedDict
from typing import Optional

import config
from api.http import HttpClient

logger = logging.getLogger("primetime.tmdb")

BASE_URL = "https://api.themoviedb.org/3"
POSTER_BASE = "https://image.tmdb.org/t/p/w500"
GRID_POSTER_BASE = "https://image.tmdb.org/t/p/w342"  # Grid tiles are 200 px wide

# Small in-memory cache: posters are fetched live and never written to disk.
_cache: "OrderedDict[tuple, str]" = OrderedDict()
_CACHE_SIZE = 1000


def grid_size(url: Optional[str]) -> Optional[str]:
    """The same TMDB poster at the smaller size grids need (about a third of the bytes)."""
    if url and url.startswith(POSTER_BASE):
        return GRID_POSTER_BASE + url[len(POSTER_BASE):]
    return url


async def get_poster(web: HttpClient, kind: str, *, tmdb_id=None, title: Optional[str] = None,
                     year=None) -> Optional[str]:
    """Poster URL for a 'movie' or 'tv' item, by TMDB id when we have one, otherwise by search."""
    key = (kind, tmdb_id, title, year)
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]

    url = await _lookup(web, kind, tmdb_id, title, year)
    if url:  # Don't remember failures; they may be a passing network error
        _cache[key] = url
        if len(_cache) > _CACHE_SIZE:
            _cache.popitem(last=False)
    return url


async def _lookup(web, kind, tmdb_id, title, year) -> Optional[str]:
    headers = {"Authorization": f"Bearer {config.TMDB_TOKEN}", "Accept": "application/json"}
    if tmdb_id and str(tmdb_id).isdigit():
        resp = await web.request_json("GET", f"{BASE_URL}/{kind}/{int(tmdb_id)}", headers=headers)
        if resp and resp.status == 200 and resp.data and resp.data.get("poster_path"):
            return POSTER_BASE + resp.data["poster_path"]
    if not title:
        return None

    params = {"query": title}
    if year and str(year).isdigit():
        params["year" if kind == "movie" else "first_air_date_year"] = str(year)
    resp = await web.request_json("GET", f"{BASE_URL}/search/{kind}", headers=headers, params=params)
    if resp and resp.status == 200 and resp.data:
        for result in resp.data.get("results") or []:
            if result.get("poster_path"):
                return POSTER_BASE + result["poster_path"]
    return None
