"""A new bot token or bot name saved in the admin panel, made known to every process of the server.

The token itself never goes over the bus: the others are only told to read it from the database again."""
import logging
import os
from typing import Optional

from core import bus

logger = logging.getLogger(__name__)


async def saved(db) -> Optional[str]:
    """The token of the admin panel: the main record first, then the older one."""
    for store, kind in ((db.game_settings, "telegram_settings"), (db.admin_settings, "telegram_bot")):
        token = (await store.find_one({"type": kind}, {"bot_token": 1}) or {}).get("bot_token")
        if token:
            return token
    return None


async def reload(db) -> None:
    """This process starts using what is saved."""
    import telegram_bot
    from core import ref_links
    from routes.telegram_login_link import forget_bot_username
    token = await saved(db)
    if token:
        os.environ["TELEGRAM_BOT_TOKEN"] = token
    bot = telegram_bot.get_telegram_bot()
    if bot is not None:
        bot.invalidate_token_cache()
    ref_links.invalidate()
    forget_bot_username()


async def changed(db) -> None:
    """Call after saving."""
    await reload(db)
    bus.publish("bot.changed", None)


async def _told(_) -> None:
    from core.database import db
    try:
        await reload(db)
    except Exception as e:
        logger.warning("the new bot token was not read: %s", e)


bus.subscribe("bot.changed", _told)
