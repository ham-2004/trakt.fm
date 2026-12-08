"""Every setting the bot uses. No other module reads the environment."""
import os

from dotenv import load_dotenv

load_dotenv()

# --- Branding ---
BRAND_NAME = "primetime"
BRAND_COLOR = 0x5B4BFF
BRAND_FOOTER = "primetime"

# --- Secrets (from .env) ---
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "")
TRAKT_API_KEY = os.getenv("TRAKT_API_KEY", "")  # The Trakt app's Client ID
TRAKT_CLIENT_SECRET = os.getenv("TRAKT_CLIENT_SECRET", "")  # Only used to finish the device-code sign-in
TMDB_TOKEN = os.getenv("TMDB_TOKEN", "")  # TMDB v4 "API Read Access Token"

REQUIRED_SETTINGS = {
    "DISCORD_TOKEN": DISCORD_TOKEN,
    "TRAKT_API_KEY": TRAKT_API_KEY,
    "TRAKT_CLIENT_SECRET": TRAKT_CLIENT_SECRET,
    "TMDB_TOKEN": TMDB_TOKEN,
}

PREFIX = os.getenv("BOT_PREFIX", ".")
DB_FILE = os.getenv("DB_FILE", "trakt_history.db")
LOG_FILE = os.getenv("LOG_FILE", "bot.log")

# An honest User-Agent: we only read public feeds and APIs.
USER_AGENT = "primetime-discord-bot/1.0 (+https://github.com/ham-2004/trakt.fm)"

# --- HTTP (S1, S2) ---
HTTP_TIMEOUT = 10
HTTP_CONNECT_TIMEOUT = 5
MAX_FEED_BYTES = 2 * 1024 * 1024
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 25_000_000
# Only these hosts are ever downloaded as images, so a feed can't point the bot anywhere else.
IMAGE_HOSTS = ("image.tmdb.org", "ltrbxd.com", "trakt.tv")

# --- Trakt limits (M5) ---
# Trakt allows 1,000 GET calls per 5 minutes per app; 3 per second keeps us at 900.
TRAKT_CALLS_PER_SECOND = 3
FIRST_SYNC_MAX_PAGES = 20
SYNC_PAGE_SIZE = 100
RESYNC_COOLDOWN_SECONDS = 60 * 60
SYNC_INTERVAL_MINUTES = 30

# --- Accounts and data (M1, data rules) ---
CODE_TTL_SECONDS = 15 * 60
RETENTION_DAYS = 90


def missing_settings():
    """Names of required settings that are empty."""
    return [name for name, value in REQUIRED_SETTINGS.items() if not value]
