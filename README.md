# primetime 🎬

A Discord bot that shows what people are watching. It reads Trakt and Letterboxd and turns that into
now-watching cards, poster grids, watchlists, stats cards and a per-server leaderboard. Built for the
primetime movie server (formerly `trakt.fm`).

## Commands

Every command works with the `.` prefix and as a `/` command. Commands use Trakt by default and
Letterboxd when you add `lb` or only have Letterboxd linked. Add `@user` to see someone else, if
their privacy setting allows it.

| Command | Short | What it does |
| --- | --- | --- |
| `.link trakt` | | Link Trakt by signing in on trakt.tv |
| `.link lb <username>` | | Link Letterboxd: make a public list named with the code it gives you, and it links you automatically |
| `.unlink [trakt/lb]` | | Unlink one or both and delete the saved history |
| `.nw [@user]` | | Now watching, or the last watch |
| `.watched [trakt/lb] [@user]` | `.w` | Last watch |
| `.grid [movies/shows/lb] [@user]` | `.g` | 3×2 poster grid of the 6 latest |
| `.wl [@user]` | | Trakt watchlist, page by page |
| `.card [@user]` | `.c` | Stats card |
| `.pick [@user]` | | Random title from a Trakt watchlist |
| `.vs @user` | | Compare watch time |
| `.board` | | This server's leaderboard |
| `.trending` | | Trending on Trakt |
| `.privacy public/server/private` | | Who can see your watching (default `server`) |
| `.forget` | | Delete everything the bot holds on you |
| `.help` | | Category menu |

Old names (`.tset`, `.tr`, `.t6`, `.t6s`, `.tw`, `.lbset`, `.lbr`, `.lb6`, ...) still work as hidden aliases.

Letterboxd is read only from each member's public RSS diary feed. Letterboxd watchlists and stats
cards are off, because they would need scraping.

## Setup

Requires Python 3.12+.

1. In the [Discord Developer Portal](https://discord.com/developers/applications), under **Bot**,
   turn on **Message Content Intent** and **Server Members Intent**.
2. Create a Trakt app at <https://trakt.tv/oauth/applications> and a TMDB read token at
   <https://www.themoviedb.org/settings/api>.
3. `pip install -r requirements.txt`
4. Copy `.env.example` to `.env` and fill it in. The bot refuses to start if a key is missing.
5. `python bot.py`

Tests: `pip install -r requirements-dev.txt`, then `pytest`.

## Layout

- `bot.py`: startup, logging, error handling
- `config.py`: every setting
- `cogs/router.py`: every command; `cogs/sync.py`: background history sync and data retention
- `handlers/`: what each command does
- `api/`: Trakt, Letterboxd (RSS), TMDB and the shared HTTP client
- `database/`: SQLite storage
- `utils/`: validation, privacy, embeds, poster grids
