"""S1, S2, M5: shared client, download limits, 429 handling and the rate limiter."""
import time

import pytest
from aiohttp import web as aioweb
from aiohttp.test_utils import TestServer

import config
from api import http
from api.http import HttpClient, RateLimiter, image_host_allowed


@pytest.mark.parametrize("url,allowed", [
    ("https://image.tmdb.org/t/p/w500/x.jpg", True),
    ("https://a.ltrbxd.com/resized/film.jpg", True),
    ("https://walter-r2.trakt.tv/images/x.jpg", True),
    ("http://image.tmdb.org/x.jpg", False),           # not https
    ("https://evil.example/x.jpg", False),
    ("https://ltrbxd.com.evil.example/x.jpg", False),
    ("https://169.254.169.254/latest/meta-data", False),
])
def test_image_host_allowlist(url, allowed):
    assert image_host_allowed(url) is allowed


async def test_rate_limiter_spaces_calls():
    limiter = RateLimiter(rate=20)
    start = time.monotonic()
    for _ in range(5):
        await limiter.wait()
    assert time.monotonic() - start >= 0.15  # 4 gaps of 0.05s; slack for coarse Windows timers


@pytest.fixture
async def server():
    state = {"429s": 0}

    async def big(request):
        return aioweb.Response(body=b"x" * (6 * 1024 * 1024), content_type="image/jpeg")

    async def html(request):
        return aioweb.Response(text="<html>", content_type="text/html")

    async def small(request):
        return aioweb.Response(body=b"\xff\xd8 tiny", content_type="image/jpeg")

    async def limited(request):
        if state["429s"] == 0:
            state["429s"] += 1
            return aioweb.json_response({}, status=429, headers={"Retry-After": "1"})
        return aioweb.json_response({"ok": True})

    app = aioweb.Application()
    app.router.add_get("/big.jpg", big)
    app.router.add_get("/page.jpg", html)
    app.router.add_get("/small.jpg", small)
    app.router.add_get("/limited", limited)
    test_server = TestServer(app)
    await test_server.start_server()
    yield test_server
    await test_server.close()


@pytest.fixture
async def client(monkeypatch):
    monkeypatch.setattr(http, "image_host_allowed", lambda url: True)  # Local test server
    c = HttpClient()
    await c.start()
    yield c
    await c.close()


async def test_images_over_5mb_are_refused(server, client):
    assert config.MAX_IMAGE_BYTES == 5 * 1024 * 1024
    assert await client.get_image(str(server.make_url("/big.jpg"))) is None


async def test_non_images_are_refused(server, client):
    assert await client.get_image(str(server.make_url("/page.jpg"))) is None


async def test_small_images_download(server, client):
    assert await client.get_image(str(server.make_url("/small.jpg"))) == b"\xff\xd8 tiny"


async def test_429_waits_for_retry_after_then_retries(server, client):
    limiter = RateLimiter(rate=100)
    start = time.monotonic()
    resp = await client.request_json("GET", str(server.make_url("/limited")), limiter=limiter)
    assert resp.status == 200 and resp.data == {"ok": True}
    assert time.monotonic() - start >= 0.8  # Retry-After: 1


async def test_network_errors_return_none(client):
    assert await client.request_json("GET", "http://127.0.0.1:1/nothing") is None
