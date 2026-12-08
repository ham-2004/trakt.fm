"""Poster grids. Downloads are capped and Pillow work runs off the event loop (S2)."""
import asyncio
from io import BytesIO
from typing import Optional

from PIL import Image, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError

import config

Image.MAX_IMAGE_PIXELS = config.MAX_IMAGE_PIXELS

POSTER_WIDTH = 200
POSTER_HEIGHT = 300
GRID_COLS = 3
GRID_ROWS = 2
TITLE_BAR = 30
PLACEHOLDER_COLOR = (32, 28, 64)


def _font(size: int = 16):
    for name in ("arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def open_poster(data: Optional[bytes]) -> Optional[Image.Image]:
    """Decodes a poster, refusing oversized or broken images. None means use the placeholder."""
    if not data:
        return None
    try:
        img = Image.open(BytesIO(data))
        width, height = img.size
        if width * height > config.MAX_IMAGE_PIXELS:
            return None
        img.draft("RGB", (POSTER_WIDTH, POSTER_HEIGHT))  # JPEGs decode at reduced size
        return ImageOps.fit(img.convert("RGB"), (POSTER_WIDTH, POSTER_HEIGHT))
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError):
        return None


def _placeholder() -> Image.Image:
    return Image.new("RGB", (POSTER_WIDTH, POSTER_HEIGHT), PLACEHOLDER_COLOR)


def _fit_title(draw, title: str, font, max_width: int) -> str:
    if draw.textlength(title, font=font) <= max_width:
        return title
    while title and draw.textlength(title + "…", font=font) > max_width:
        title = title[:-1]
    return title + "…"


def render_grid(posters: list[tuple[Optional[bytes], str]]) -> BytesIO:
    """Builds a 3×2 grid from (image bytes or None, title) pairs. Never raises on a bad image (M7)."""
    grid = Image.new("RGB", (POSTER_WIDTH * GRID_COLS, POSTER_HEIGHT * GRID_ROWS), (0, 0, 0))
    font = _font()
    for index, (data, title) in enumerate(posters[:GRID_COLS * GRID_ROWS]):
        img = open_poster(data) or _placeholder()
        draw = ImageDraw.Draw(img)
        draw.rectangle([(0, POSTER_HEIGHT - TITLE_BAR), (POSTER_WIDTH, POSTER_HEIGHT)], fill=(0, 0, 0))
        draw.text((8, POSTER_HEIGHT - TITLE_BAR + 6), _fit_title(draw, title, font, POSTER_WIDTH - 16),
                  font=font, fill=(255, 255, 255))
        grid.paste(img, ((index % GRID_COLS) * POSTER_WIDTH, (index // GRID_COLS) * POSTER_HEIGHT))

    buffer = BytesIO()
    grid.save(buffer, format="WEBP", quality=85)
    buffer.seek(0)
    return buffer


async def build_grid(web, items: list[tuple[Optional[str], str]]) -> BytesIO:
    """items: (poster URL or None, title). Downloads in parallel, renders in a worker thread."""
    async def fetch(url):
        return await web.get_image(url) if url else None

    blobs = await asyncio.gather(*(fetch(url) for url, _ in items))
    return await asyncio.to_thread(render_grid, [(blob, title) for blob, (_, title) in zip(blobs, items)])
