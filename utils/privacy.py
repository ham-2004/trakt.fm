"""Who may see whose data (M4). Every lookup of another user goes through can_view."""


def shares_server(bot, a_id: int, b_id: int) -> bool:
    """True if both users are members of a server the bot is in (needs the members intent)."""
    return any(guild.get_member(a_id) and guild.get_member(b_id) for guild in bot.guilds)


def in_any_server(bot, user_id: int) -> bool:
    return any(guild.get_member(user_id) for guild in bot.guilds)


def can_view(bot, viewer_id: int, target_id: int, privacy: str) -> bool:
    if viewer_id == target_id:
        return True
    if privacy == "public":
        return True
    if privacy == "server":
        return shares_server(bot, viewer_id, target_id)
    return False
