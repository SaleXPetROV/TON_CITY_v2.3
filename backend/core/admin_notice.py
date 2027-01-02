"""A word to the owner: every admin account (bell and Telegram) and the admin chat of the bot."""
import logging

logger = logging.getLogger(__name__)


async def tell_admins(db, title: str, text: str) -> None:
    """The admin chat of the bot gets the message only if no admin account has that chat (nothing comes twice)."""
    from core.notify import notify_user
    chats = set()
    async for admin in db.users.find({"$or": [{"is_admin": True}, {"role": "ADMIN"}]}, {"_id": 0}):
        chats.add(str(admin.get("telegram_chat_id") or ""))
        await notify_user(db, admin, title, text, type_key="system", priority="warning", pretranslated=True)
    bot = await db.admin_settings.find_one({"type": "telegram_bot"}) or {}
    chat = str(bot.get("admin_telegram_id") or "").strip()
    if chat and chat not in chats:
        from telegram_bot import get_telegram_bot
        try:
            if get_telegram_bot():
                await get_telegram_bot().send_message(chat, f"<b>{title}</b>\n\n{text}")
        except Exception as e:
            logger.warning("the admin chat was not told «%s»: %s", title, e)
