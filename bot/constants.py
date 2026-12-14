"""Protocol constants for Fighter Empire.

These values version the game-state/sync protocol shared by the bot
and Mini App. They are deliberately separate from player balances and
economy tuning so a protocol review never silently changes rewards.
"""

# Game protocol implemented by bot/bot.py and miniapp/index.html.
GAME_PROTOCOL = (
    "Telegram text-and-button strategy protocol with inline-keyboard "
    "actions, reply-targeted attacks and transfers, Mini App state "
    "snapshots, and version-checked save synchronization"
)  # Bot remains authoritative; stale Mini App saves are rejected

# Semantic version of the bot/Mini App synchronization contract.
GAME_PROTOCOL_VERSION = "0.1.0"

# Recommended interval, in seconds, for reviewing live events, economy
# balance, and sync compatibility. 7200 seconds = 2 hours; it does
# not reset players or grant rewards automatically.
PROTOCOL_UPGRADE_FREQUENCY = 7200

# Military systems unlock at this player level for non-owner accounts.
MILITARY_UNLOCK_LEVEL = 25

__all__ = [
    "GAME_PROTOCOL",
    "GAME_PROTOCOL_VERSION",
    "PROTOCOL_UPGRADE_FREQUENCY",
    "MILITARY_UNLOCK_LEVEL",
]
