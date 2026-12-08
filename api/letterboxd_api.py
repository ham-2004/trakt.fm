"""Letterboxd, read only through each member's public RSS feed.

Profile pages, watchlists and stats need HTML scraping, which Letterboxd blocks for honest clients,
so they stay off until Letterboxd grants API access (decision on [A12]).
"""
import logging
import re
import xml.etree.ElementTree as ET
from typing import NamedTuple, Optional
from urllib.parse import quote, urlsplit

from api.http import HttpClient
from utils.validation import is_valid_letterboxd_username

logger = logging.getLogger("primetime.letterboxd")

BASE_URL = "https://letterboxd.com"
NS = {"letterboxd": "https://letterboxd.com", "tmdb": "https://themoviedb.org"}
POSTER_RE = re.compile(r'<img src="(https://[^"]+)"')


class Feed(NamedTuple):
    slug: str              # Canonical username, from the feed's own link
    diary: list[dict]      # Newest first
    list_texts: list[str]  # Title and description of each list in the feed


def format_stars(rating) -> Optional[str]:
    """3.5 -> '★★★½'."""
    if rating is None:
        return None
    return "★" * int(rating) + ("½" if rating % 1 else "")


async def get_feed(web: HttpClient, username: str) -> Optional[Feed]:
    """The member's RSS feed, or None if the account doesn't exist or the feed can't be read."""
    if not is_valid_letterboxd_username(username):
        raise ValueError("invalid Letterboxd username")
    resp = await web.get_text(f"{BASE_URL}/{quote(username, safe='')}/rss/")
    if not resp or resp.status != 200 or not resp.data:
        return None
    return parse_feed(resp.data)


def parse_feed(text: str) -> Optional[Feed]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        logger.warning("Unreadable Letterboxd feed")
        return None

    channel = root.find("channel")
    link = channel.findtext("link") if channel is not None else None
    slug = urlsplit(link or "").path.strip("/").lower()
    if not is_valid_letterboxd_username(slug):
        return None

    diary, list_texts = [], []
    for item in root.iter("item"):
        title = item.findtext("letterboxd:filmTitle", namespaces=NS)
        if not title:
            # Lists (and other non-film items) — kept only for ownership codes
            list_texts.append(f"{item.findtext('title') or ''}\n{item.findtext('description') or ''}")
            continue
        watched_date = item.findtext("letterboxd:watchedDate", namespaces=NS)
        if not watched_date:
            continue  # Review-only items

        rating_text = item.findtext("letterboxd:memberRating", namespaces=NS)
        try:
            rating = float(rating_text) if rating_text else None
        except ValueError:
            rating = None
        poster = POSTER_RE.search(item.findtext("description") or "")

        diary.append({
            "title": title,
            "year": item.findtext("letterboxd:filmYear", namespaces=NS),
            "rating": rating,
            "watched_date": watched_date,
            "rewatch": item.findtext("letterboxd:rewatch", namespaces=NS) == "Yes",
            "link": item.findtext("link"),
            "tmdb_id": item.findtext("tmdb:movieId", namespaces=NS),
            "poster_url": poster.group(1) if poster else None,
        })
    return Feed(slug, diary, list_texts)


def feed_has_code(feed: Feed, code: str) -> bool:
    return any(code.lower() in text.lower() for text in feed.list_texts)
