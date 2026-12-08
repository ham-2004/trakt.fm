"""Trakt API. Every call goes through the shared limiter, and usernames are validated and URL-encoded."""
import logging
import time
from datetime import datetime
from typing import Optional
from urllib.parse import quote

import config
from api.http import HttpClient, Response
from utils.validation import is_valid_trakt_username

logger = logging.getLogger("primetime.trakt")

BASE_URL = "https://api.trakt.tv"


def _headers(access_token: Optional[str] = None) -> dict:
    headers = {
        "Content-Type": "application/json",
        "trakt-api-version": "2",
        "trakt-api-key": config.TRAKT_API_KEY,
    }
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    return headers


def _client(**fields) -> dict:
    """OAuth body fields; the secret is sent only for apps that have one."""
    body = {"client_id": config.TRAKT_API_KEY, **fields}
    if config.TRAKT_CLIENT_SECRET:
        body["client_secret"] = config.TRAKT_CLIENT_SECRET
    return body


def _user_url(username: str, *path: str) -> str:
    if not is_valid_trakt_username(username):
        raise ValueError("invalid Trakt username")
    return "/".join([BASE_URL, "users", quote(username, safe=""), *path])


# Trakt's CDN caches each exact URL for up to an hour, so a user's history could be an hour old.
# A value that changes every minute keeps user data at most a minute stale while still letting
# repeat requests within the minute share Trakt's cache.
FRESHNESS_SECONDS = 60


def fresh_params(url: str, params=None) -> dict:
    params = dict(params or {})
    if "/users/" in url:
        params["fresh"] = int(time.time() // FRESHNESS_SECONDS)
    return params


async def _get(web: HttpClient, url: str, params=None, access_token=None) -> Optional[Response]:
    return await web.request_json("GET", url, headers=_headers(access_token), params=fresh_params(url, params),
                                  limiter=web.trakt_limiter)


async def _get_ok(web: HttpClient, url: str, params=None):
    resp = await _get(web, url, params)
    return resp.data if resp and resp.status == 200 else None


async def get_profile(web: HttpClient, username: str) -> Optional[dict]:
    return await _get_ok(web, _user_url(username), {"extended": "full"})


async def get_watching(web: HttpClient, username: str) -> Optional[dict]:
    """What the user is playing right now. None when nothing is (Trakt answers 204)."""
    return await _get_ok(web, _user_url(username, "watching"))


async def get_stats(web: HttpClient, username: str) -> Optional[dict]:
    return await _get_ok(web, _user_url(username, "stats"))


async def get_watchlist(web: HttpClient, username: str, limit: int = 500) -> Optional[list]:
    return await _get_ok(web, _user_url(username, "watchlist"), {"page": 1, "limit": limit})


async def get_history(web: HttpClient, username: str, kind: Optional[str] = None, *, page: int = 1,
                      limit: int = config.SYNC_PAGE_SIZE, start_at: Optional[str] = None,
                      full: bool = True) -> Optional[list]:
    """One page of watch history, newest first. `kind` is 'movies', 'shows' or None for both.
    `full` adds runtimes and other details; leave it off when only titles and ids are needed."""
    path = ["history"] + ([kind] if kind in ("movies", "shows") else [])
    params = {"page": page, "limit": limit}
    if full:
        params["extended"] = "full"
    if start_at:
        params["start_at"] = start_at
    return await _get_ok(web, _user_url(username, *path), params)


async def fetch_new_history(web: HttpClient, username: str, since: Optional[str] = None,
                            max_pages: int = config.FIRST_SYNC_MAX_PAGES) -> list:
    """History newer than `since` (or the latest `max_pages` pages on a first sync).

    Stops quietly on an error and returns whatever was fetched so far (M7).
    """
    entries = []
    for page in range(1, max_pages + 1):
        # Network errors come back as None, so a partial sync keeps what it already has
        batch = await get_history(web, username, page=page, start_at=since)
        if not batch:
            break
        entries.extend(batch)
        if len(batch) < config.SYNC_PAGE_SIZE:
            break
    return entries


async def count(web: HttpClient, username: str, *path: str) -> Optional[int]:
    """Total items in a paginated list, read from Trakt's header with a one-item request."""
    resp = await _get(web, _user_url(username, *path), {"page": 1, "limit": 1})
    if not resp or resp.status != 200:
        return None
    try:
        return int(resp.headers.get("X-Pagination-Item-Count"))
    except (TypeError, ValueError, AttributeError):
        return len(resp.data) if isinstance(resp.data, list) else None


async def get_trending(web: HttpClient, limit: int = 5) -> list:
    """Trending movies and shows merged, most watchers first."""
    combined = []
    for kind in ("movies", "shows"):
        data = await _get_ok(web, f"{BASE_URL}/{kind}/trending", {"limit": limit})
        combined.extend(data or [])
    combined.sort(key=lambda item: item.get("watchers", 0), reverse=True)
    return combined[:limit]


# --- History helpers (M7: never crash on odd entries) ---

def parse_time(value) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def media_of(entry: dict) -> Optional[tuple[str, dict]]:
    """('movie', movie) or ('show', show) for a history or watchlist entry, None for anything else."""
    if not isinstance(entry, dict):
        return None
    for kind in ("movie", "show"):
        item = entry.get(kind)
        if isinstance(item, dict):
            return kind, item
    return None


def usable_entries(history) -> list[dict]:
    """History entries that have a known media type and a readable watch date."""
    return [e for e in history or [] if media_of(e) and parse_time(e.get("watched_at"))]


# --- Device-code sign-in (M1) ---

async def request_device_code(web: HttpClient) -> Optional[dict]:
    resp = await web.request_json("POST", f"{BASE_URL}/oauth/device/code", headers=_headers(),
                                  json={"client_id": config.TRAKT_API_KEY}, limiter=web.trakt_limiter)
    return resp.data if resp and resp.status == 200 else None


def activation_url(code: dict) -> str:
    """The activation page with the user's code already filled in, so they only sign in and approve."""
    return f"{code['verification_url']}?user_code={quote(code['user_code'], safe='')}"


async def poll_device_token(web: HttpClient, device_code: str) -> Optional[Response]:
    """200 = approved, 400 = still waiting, 404/409/410/418 = invalid, used, expired or denied, 429 = slow down."""
    return await web.request_json("POST", f"{BASE_URL}/oauth/device/token", headers=_headers(),
                                  json=_client(code=device_code), limiter=web.trakt_limiter, retries=0)


async def get_signed_in_slug(web: HttpClient, access_token: str) -> Optional[str]:
    resp = await _get(web, f"{BASE_URL}/users/me", access_token=access_token)
    if not resp or resp.status != 200 or not isinstance(resp.data, dict):
        return None
    return (resp.data.get("ids") or {}).get("slug")


async def revoke_token(web: HttpClient, access_token: str):
    """We only need the username, so the token is thrown away straight after sign-in."""
    await web.request_json("POST", f"{BASE_URL}/oauth/revoke", headers=_headers(),
                           json=_client(token=access_token), limiter=web.trakt_limiter, retries=0)
