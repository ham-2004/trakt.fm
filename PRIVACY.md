# Privacy Policy

primetime ("the Bot") stores only what its commands need, and deletes it when you ask.

## What the Bot stores

| Data | Why | Kept until |
| --- | --- | --- |
| Your Discord user ID | Links you to your accounts | You run `.forget` |
| Your Trakt and Letterboxd usernames | To fetch your data | You run `.unlink` or `.forget` |
| Your privacy setting | Decides who can see your data | You run `.forget` |
| Your Trakt watch history: title, year, season and episode, time watched | Leaderboard counts and comparisons | You run `.unlink` or `.forget` |
| A pending verification code | Proves you own a Letterboxd account | It's used, or after 15 minutes |

When you link Trakt, you sign in on trakt.tv. The Bot uses that sign-in only to learn your username,
then revokes it straight away. It does not keep any Trakt token.

## What the Bot does not store

Your location, bio, avatar, messages or the member lists of servers. Posters, stats and Letterboxd
diary entries are fetched live when you run a command and are not saved.

## Who can see your data

You choose with `.privacy`:

- `server` (the default): people in a server you share with the Bot.
- `public`: anyone using the Bot.
- `private`: only you. You're also left off leaderboards.

A server's leaderboard only lists that server's members who aren't private.

## Deleting your data

- `.unlink` removes a linked account and all history saved for it.
- `.forget` removes everything the Bot holds on you.
- If you leave every server the Bot is in, your saved watch history is deleted after 90 days.

Logs record Discord IDs and usernames only when something goes wrong, and are rotated automatically.
The database and its backups are never published.

We do not share or sell any data.

For questions, join our Discord: https://discord.gg/mDBHCd3u
