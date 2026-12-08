"""The one HTTP client the bot uses: shared session, timeouts, rate limiting and safe downloads."""
import asyncio
import logging
import time
from typing import Any, NamedTuple, Optional
from urllib.parse import urlsplit

import aiohttp

import config

logger = logging.getLogger("primetime.http")

MAX_RETRY_AFTER = 60


class Response(NamedTuple):
    status: int
    data: Any
    headers: Any = None


class RateLimiter:
    """Spaces out calls so no more than `rate` start per second, across every caller."""

    def __init__(self, rate: float):
        self._interval = 1 / rate
        self._next = 0.0
        self._lock = asyncio.Lock()

    async def wait(self):
        async with self._lock:
            now = time.monotonic()
            start = max(now, self._next)
            self._next = start + self._interval
        if start > now:
            await asyncio.sleep(start - now)

    def pause(self, seconds: float):
        """Hold every caller back, e.g. after a 429."""
        self._next = max(self._next, time.monotonic() + seconds)


def image_host_allowed(url: str) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(
        host == allowed or host.endswith("." + allowed) for allowed in config.IMAGE_HOSTS
    )


class HttpClient:
    def __init__(self):
        self.session: Optional[aiohttp.ClientSession] = None
        self.trakt_limiter = RateLimiter(config.TRAKT_CALLS_PER_SECOND)

    async def start(self):
        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=config.HTTP_TIMEOUT, connect=config.HTTP_CONNECT_TIMEOUT),
            headers={"User-Agent": config.USER_AGENT},
        )

    async def close(self):
        if self.session:
            await self.session.close()

    async def request_json(self, method: str, url: str, *, headers=None, params=None, json=None,
                           limiter: Optional[RateLimiter] = None, retries: int = 2) -> Optional[Response]:
        """Returns the status and parsed JSON (None for empty bodies), or None on a network error."""
        for attempt in range(retries + 1):
            if limiter:
                await limiter.wait()
            try:
                async with self.session.request(method, url, headers=headers, params=params, json=json) as resp:
                    if resp.status == 429 and attempt < retries:
                        delay = _retry_after(resp)
                        logger.warning("429 from %s, waiting %ss", urlsplit(url).hostname, delay)
                        if limiter:
                            limiter.pause(delay)
                        else:
                            await asyncio.sleep(delay)
                        continue
                    data = None
                    if resp.status != 204 and resp.content_type == "application/json":
                        data = await resp.json()
                    return Response(resp.status, data, resp.headers.copy())
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
                logger.warning("%s %s failed: %s", method, _safe_url(url), type(e).__name__)
                return None
        return None

    async def get_text(self, url: str, max_bytes: int = config.MAX_FEED_BYTES) -> Optional[Response]:
        """GETs a text document such as an RSS feed, refusing anything over `max_bytes`."""
        try:
            async with self.session.get(url) as resp:
                if resp.status != 200:
                    return Response(resp.status, None)
                body = await _read_capped(resp, max_bytes)
                if body is None:
                    logger.warning("Refused oversized response from %s", _safe_url(url))
                    return None
                return Response(200, body.decode(resp.charset or "utf-8", errors="replace"))
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            logger.warning("GET %s failed: %s", _safe_url(url), type(e).__name__)
            return None

    async def get_image(self, url: str) -> Optional[bytes]:
        """Downloads an image from an allowed host, up to MAX_IMAGE_BYTES. None if anything is off."""
        if not url or not image_host_allowed(url):
            return None
        try:
            async with self.session.get(url) as resp:
                if resp.status != 200 or not resp.content_type.startswith("image/"):
                    return None
                return await _read_capped(resp, config.MAX_IMAGE_BYTES)
        except (aiohttp.ClientError, asyncio.TimeoutError):
            return None


async def _read_capped(resp: aiohttp.ClientResponse, max_bytes: int) -> Optional[bytes]:
    if resp.content_length is not None and resp.content_length > max_bytes:
        return None
    chunks, size = [], 0
    async for chunk in resp.content.iter_chunked(64 * 1024):
        size += len(chunk)
        if size > max_bytes:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def _retry_after(resp: aiohttp.ClientResponse) -> float:
    try:
        return min(max(float(resp.headers.get("Retry-After", 1)), 1), MAX_RETRY_AFTER)
    except ValueError:
        return 1


def _safe_url(url: str) -> str:
    """Host and path only, so query strings never reach the log."""
    parts = urlsplit(url)
    return f"{parts.hostname}{parts.path}"
