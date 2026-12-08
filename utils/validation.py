"""Username rules (M2). Anything that fails these never reaches a URL or the database."""
import re

TRAKT_USERNAME = re.compile(r"[A-Za-z0-9_-]{1,40}")
LETTERBOXD_USERNAME = re.compile(r"[A-Za-z0-9_]{1,15}")


def is_valid_trakt_username(value) -> bool:
    return isinstance(value, str) and TRAKT_USERNAME.fullmatch(value) is not None


def is_valid_letterboxd_username(value) -> bool:
    return isinstance(value, str) and LETTERBOXD_USERNAME.fullmatch(value) is not None
