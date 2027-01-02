"""Announcements: the texts, the pictures, sending to the game and to Telegram."""
import os
import uuid
import asyncio
from typing import Optional, Any, Dict, List
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Body, File, UploadFile
from pydantic import BaseModel

from api.access import get_admin_user
from api.base import db, logger, manager
from api.bot_webhook import _detect_backend_url
from api.models import User
from core import long_jobs

api_router = APIRouter(prefix="/api")
admin_router = APIRouter(prefix="/api/admin")


class AnnouncementButton(BaseModel):
    text: str
    url: str

class AnnouncementTranslation(BaseModel):
    title: Optional[str] = ""
    message: str
    image_url: Optional[str] = None
    buttons: List[AnnouncementButton] = []

class AnnouncementPayload(BaseModel):
    title: Optional[str] = ""
    # `message` is optional at the top level so that admins can broadcast in
    # multi-language mode (`translations`) without also providing a fallback
    # top-level message. When `translations` is empty the handler will still
    # enforce that `message` is non-empty (returns 400).
    message: Optional[str] = ""
    lang: str = "all"
    image_url: Optional[str] = None  # Optional image (URL or data: URI)
    buttons: List[AnnouncementButton] = []
    # Optional scheduled publish time (ISO UTC). If set and in the future, the
    # announcement is stored as "scheduled" and published by the background job.
    scheduled_at: Optional[str] = None
    # Multi-language broadcast (optional): if provided, each user receives the
    # variant matching their preferred language. Recognised languages are the
    # 8 languages supported across the project + bot:
    # gb (English), ru, es, cn (Chinese), fr, de, jp (Japanese), kr (Korean).
    translations: Optional[Dict[str, AnnouncementTranslation]] = None
    # Translate the missing languages with LibreTranslate before the broadcast (on by default).
    auto_translate: bool = True
    # Language of the post in the Telegram channel (en ru es zh fr de ja ko id); empty = the language written in.
    channel_lang: Optional[str] = None


# Maps used to route per-user variants. The project's user profile uses ISO-ish
# codes (`en`, `zh`, `ja`, `ko`); the admin broadcast form uses the aliases
# from the user requirement (`gb`, `cn`, `jp`, `kr`). Both sides agree on
# ru/es/fr/de. The maps below are the single source of truth.
BROADCAST_LANG_ALIASES = {
    "gb": "en", "cn": "zh", "jp": "ja", "kr": "ko",
    # identity mappings for the rest so lookup never fails
    "en": "en", "ru": "ru", "es": "es", "zh": "zh",
    "fr": "fr", "de": "de", "ja": "ja", "ko": "ko",
    "id": "id", "in": "id",
}


def _normalize_broadcast_lang(code: str) -> str:
    if not code:
        return "en"
    c = str(code).lower().strip().replace("_", "-")
    if c in BROADCAST_LANG_ALIASES:
        return BROADCAST_LANG_ALIASES[c]
    base = c.split("-")[0]                 # Telegram sends e.g. "pt-br", "zh-hans", "en-US"
    return BROADCAST_LANG_ALIASES.get(base, base)


def _pick_translation(translations: dict, target_lang: str) -> dict:
    """Return the best variant for the requested target language.
    Falls back to English → Russian → first available."""
    if not translations:
        return {}
    # Normalise keys once — accept both `gb` and `en` variants transparently.
    norm = {}
    for k, v in translations.items():
        norm[_normalize_broadcast_lang(k)] = v
    tl = _normalize_broadcast_lang(target_lang)
    if tl in norm:
        return norm[tl]
    for fallback in ("en", "ru"):
        if fallback in norm:
            return norm[fallback]
    # last resort — return the first entry
    for v in norm.values():
        return v
    return {}


# ── HTML sanitization for Telegram ────────────────────────────────────────
# Telegram's parse_mode="HTML" only accepts a specific whitelist of tags. If
# the admin's message (which supports rich HTML for the in-app notification —
# <br>, <p>, <span>, <strong>, <em>, etc.) contains anything outside that
# whitelist, Telegram rejects the WHOLE message with HTTP 400 and the user
# never receives it. This was the reported bug: multi-language announcements
# reached the in-app notification center but disappeared from the bot AND the
# admin channel.
#
# Telegram accepts (per https://core.telegram.org/bots/api#html-style):
#   <b>, <strong>, <i>, <em>, <u>, <ins>, <s>, <strike>, <del>,
#   <a href="...">, <code>, <pre>, <tg-spoiler>, <span class="tg-spoiler">,
#   <blockquote>, <blockquote expandable>
# Everything else is stripped (tags removed, INNER TEXT kept). <br> family is
# translated to a real newline. Common block-level tags (<p>, <div>) get a
# trailing newline so the rendered text keeps its visual paragraphing.

_TG_ALLOWED_TAGS = {
    "b", "strong", "i", "em", "u", "ins", "s", "strike", "del",
    "a", "code", "pre", "blockquote", "tg-spoiler",
}


def sanitize_html_for_telegram(text: str) -> str:
    """Return `text` reduced to tags Telegram's HTML parse mode accepts.

    - <br>, <br/>, <br /> → newline.
    - <p>...</p>, <div>...</div> → keep content + append newline on close.
    - <span> that isn't the tg-spoiler class → stripped (content kept).
    - <a href=".."> keeps only the `href` attribute.
    - All other tags → stripped (content kept).
    - Bracketed sequences that don't look like a real tag are left alone,
      so plain text like "2 < 3" is preserved.
    """
    import re
    if not text:
        return ""
    s = str(text)
    # 1) <br> family → newline
    s = re.sub(r"<\s*br\s*/?\s*>", "\n", s, flags=re.IGNORECASE)
    # 2) </p> and </div> → newline (paragraph breaks preserved visually)
    s = re.sub(r"</\s*(p|div)\s*>", "\n", s, flags=re.IGNORECASE)

    def _clean(match: "re.Match") -> str:
        raw = match.group(0)
        closing = match.group(1) == "/"
        tag = match.group(2).lower()
        attrs = match.group(3) or ""

        # tg-spoiler via <span class="tg-spoiler">…</span> is the ONE <span>
        # variant Telegram accepts; rewrite it to the canonical <tg-spoiler>.
        if tag == "span":
            if closing:
                return "</tg-spoiler>" if "tg-spoiler" in raw else ""
            if re.search(r'class\s*=\s*[\"\']?[^\"\'>]*tg-spoiler', attrs, flags=re.IGNORECASE):
                return "<tg-spoiler>"
            return ""

        if tag not in _TG_ALLOWED_TAGS:
            return ""  # unknown/unsupported tag → drop, keep inner text

        if closing:
            return f"</{tag}>"

        # For <a>, keep only href="..."; strip everything else.
        if tag == "a":
            m = re.search(r"""href\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", attrs, flags=re.IGNORECASE)
            href = (m.group(1) or m.group(2) or m.group(3)) if m else ""
            if not href:
                return ""  # anchor without href → drop tag, keep content
            # Escape the href minimally so it can't break the attribute
            safe = href.replace('"', "%22")
            return f'<a href="{safe}">'

        # For every other allowed tag: drop attributes to stay safe.
        return f"<{tag}>"

    # Matches: <tag ...>, </tag> — capture (closing?, tag, rest)
    tag_re = re.compile(r"<\s*(/?)\s*([a-zA-Z][a-zA-Z0-9-]*)([^>]*)>")
    s = tag_re.sub(_clean, s)

    # Collapse 3+ blank lines to 2 (Telegram doesn't render more anyway).
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s


def _strip_all_html(text: str) -> str:
    """Remove ALL HTML tags, leaving only the inner text. Used as a plain-text
    fallback when Telegram rejects an HTML payload (400) so the channel/user
    still receives the announcement text."""
    import re
    if not text:
        return ""
    return re.sub(r"<[^>]+>", "", str(text)).strip()


# Telegram caption cap for sendPhoto. A caption longer than this is rejected
# (or must be clipped, which can break an HTML tag and get the whole sendPhoto
# rejected with HTTP 400).
_TG_PHOTO_CAPTION_LIMIT = 1024


async def _tg_send_announcement(tg_bot, chat_id, caption: str, image, reply_markup=None, public_url=None) -> bool:
    """Deliver ONE announcement to ONE Telegram chat, ALWAYS keeping the photo
    TOGETHER with the text.

    Telegram's photo *caption* is capped at 1024 chars; the old code clipped it
    (often mid-HTML-tag), Telegram rejected the whole sendPhoto (HTTP 400), and
    the code fell back to a text-only sendMessage — dropping the image (the
    reported bug). Strategy that keeps image+text together:
      • no image             → sendMessage (plain-text retry on 400).
      • image, caption≤1024  → sendPhoto WITH caption (image+text, one message);
                               plain-caption retry on failure.
      • image, caption>1024  → for an HTTP(S) image, ONE sendMessage with the
                               image shown as a LARGE PREVIEW ABOVE the full
                               text (no 1024 cap) — image+text stay together.
      • data: URI or preview fails → sendPhoto(no caption) + full text so both
                               still arrive.
    Returns True if anything was delivered."""
    caption = caption or ""
    # `public_url`: the picture's address reachable by Telegram (our stored media file served by this server),
    # used only for the «large preview above a long text» mode; `image` itself may be our local media path.
    preview_src = public_url or (image if isinstance(image, str) and image.startswith("http") else None)
    is_url_image = bool(preview_src)

    def _dead():
        # the chat blocked the bot / does not exist: any other way of sending fails too — don't spend the
        # broadcast's Telegram rate on 3–4 more attempts for this chat
        return (getattr(tg_bot, "last_failure", None) or {}).get(str(chat_id)) in ("blocked", "not_found")

    async def _text(txt, markup, link_preview=None):
        ok = await tg_bot.send_message(chat_id, txt, reply_markup=markup, link_preview_options=link_preview)
        if ok is False and not _dead():
            ok = await tg_bot.send_message(chat_id, _strip_all_html(txt), parse_mode="", reply_markup=markup, link_preview_options=link_preview)
        return ok

    def _preview(url):
        # Large image rendered ABOVE the message text (Bot API 7.0+).
        return {"url": url, "prefer_large_media": True, "show_above_text": True}

    if not image:
        return await _text(caption, reply_markup)

    if len(caption) <= _TG_PHOTO_CAPTION_LIMIT:
        # Fits in a photo caption → image + text in a SINGLE photo message.
        ok = await tg_bot.send_photo(chat_id, image, caption=caption, reply_markup=reply_markup)
        if ok is False and _dead():
            return False
        if ok is False:
            ok = await tg_bot.send_photo(chat_id, image, caption=_strip_all_html(caption), parse_mode="", reply_markup=reply_markup)
        if ok is False and is_url_image:
            # Keep them together via a large preview above the text.
            ok = await _text(caption, reply_markup, link_preview=_preview(preview_src))
        if ok is False:
            # Last resort — deliver the photo, then the text (both, never lost).
            ok_photo = await tg_bot.send_photo(chat_id, image, caption="")
            ok_text = await _text(caption, reply_markup)
            ok = bool(ok_photo or ok_text)
        return ok

    # Caption too long for a photo caption. Keep image+text TOGETHER in ONE
    # message using a large preview above the text (works for public URLs).
    if is_url_image:
        ok = await _text(caption, reply_markup, link_preview=_preview(preview_src))
        if ok is not False or _dead():
            return ok
    # data: URI (no link preview) or preview failed → photo + full text.
    ok_photo = await tg_bot.send_photo(chat_id, image, caption="")
    ok_text = await _text(caption, reply_markup)
    return bool(ok_photo or ok_text)


# Only ONE broadcast fan-out may run at a time — across ALL server processes. A second «Отправить» click (or a
# scheduled publish overlapping a manual one, or a click handled by another worker) would otherwise start a parallel
# fan-out and multiply DB + Telegram load. The lock is a document in the database with a short expiry that the
# running fan-out keeps extending every second, so a crashed / restarted server frees it within 2 minutes.
_broadcast_active = False          # this process is running a fan-out (fast local check)
_BROADCAST_LOCK_TTL = 120


async def _broadcast_lock_take(ann_id: str) -> bool:
    now = datetime.now(timezone.utc)
    await db.admin_settings.update_one({"type": "broadcast_lock"},
                                       {"$setOnInsert": {"type": "broadcast_lock", "until": ""}}, upsert=True)
    r = await db.admin_settings.update_one(
        {"type": "broadcast_lock", "$or": [{"until": ""}, {"until": {"$lt": now.isoformat()}}]},
        {"$set": {"until": (now + timedelta(seconds=_BROADCAST_LOCK_TTL)).isoformat(), "announcement_id": ann_id,
                  "pid": os.getpid(), "taken_at": now.isoformat()}})
    return r.modified_count == 1


async def _broadcast_lock_refresh(ann_id: str) -> None:
    until = (datetime.now(timezone.utc) + timedelta(seconds=_BROADCAST_LOCK_TTL)).isoformat()
    await db.admin_settings.update_one({"type": "broadcast_lock", "announcement_id": ann_id}, {"$set": {"until": until}})


async def _broadcast_lock_release(ann_id: str) -> None:
    try:
        await db.admin_settings.update_one({"type": "broadcast_lock", "announcement_id": ann_id}, {"$set": {"until": ""}})
    except Exception as e:
        logger.warning(f"broadcast lock release failed: {e}")


async def _run_announcement_guarded(announcement: dict):
    """Run the fan-out in the background (the caller already holds the broadcast lock); log any crash and always
    free the lock."""
    global _broadcast_active
    _broadcast_active = True
    try:
        await _publish_announcement(announcement)
    except Exception as e:
        logger.error(f"Announcement fan-out crashed: {e}", exc_info=True)
        try:
            await db.announcements.update_one({"id": announcement.get("id")}, {"$set": {
                "delivery.status": "failed", "delivery.error": str(e)[:300],
                "delivery.finished_at": datetime.now(timezone.utc).isoformat()}})
        except Exception:
            pass
    finally:
        _broadcast_active = False
        await _broadcast_lock_release(announcement.get("id") or "")


async def _mailing(_db, ann_id: str) -> None:
    announcement = await db.announcements.find_one({"id": ann_id}, {"_id": 0})
    if announcement:
        await _broadcast_lock_refresh(ann_id)
        await _run_announcement_guarded(announcement)
    else:
        await _broadcast_lock_release(ann_id)


async def _mailing_interrupted(_db, ann_id: str) -> None:
    await db.announcements.update_one({"id": ann_id, "delivery.status": {"$nin": ["done", "stopped", "failed"]}}, {"$set": {
        "delivery.status": "failed", "delivery.error": "Рассылка прервана перезапуском сервера",
        "delivery.finished_at": datetime.now(timezone.utc).isoformat()}})
    await _broadcast_lock_release(ann_id)


long_jobs.register("announcement", _mailing, _mailing_interrupted)


def _broadcast_rates():
    """(telegram messages / s, in-app notifications / s). Telegram allows a bot ~30 messages/s in total — going over
    only makes Telegram answer 429 «wait N s», so the Telegram pace is capped at 30. In-app delivery is our own
    database: 50 / s by default (ANNOUNCEMENT_INAPP_PER_SEC)."""
    # NB: the old per-MINUTE setting BROADCAST_RATE_PER_MIN is not used any more — a value like 50 there meant
    # «50 per minute» (< 1 message / s) and made a broadcast to 1 000 chats take 20 minutes.
    try:
        tg = float(os.environ.get("BROADCAST_TG_PER_SEC") or 30)
    except Exception:
        tg = 30.0
    try:
        inapp = float(os.environ.get("ANNOUNCEMENT_INAPP_PER_SEC", "50"))
    except Exception:
        inapp = 50.0
    return max(1.0, min(tg, 30.0)), max(1.0, min(inapp, 1000.0))


def _public_media_url(image: Optional[str]) -> Optional[str]:
    """Absolute URL of our stored picture (for Telegram's large link preview), or None if unknown."""
    if not image or not isinstance(image, str):
        return None
    if image.startswith("http"):
        return image
    if image.startswith("/api/"):
        base = _detect_backend_url()
        return f"{base}{image}" if base.startswith("https://") else None
    return None


async def _publish_announcement(announcement: dict):
    """Side-effects of publishing an announcement: WebSocket broadcast, per-user in-app notifications and the
    Telegram fan-out. Reused by the create endpoint (publish-now) and by the scheduler (scheduled publish).

    Two deliveries run side by side, each at its own pace (see `_broadcast_rates`):
      • in-app — every account of the project gets a notification (batches inserted at 50/s by default);
      • Telegram — every bot subscriber (everyone who started the bot, linked to an account or not), one message
        per chat, ~25 msg/s (Telegram's limit is ~30/s).
    Counters (`announcement.delivery`) are saved every second, the admin window shows them live.

    If `announcement["translations"]` is present, each recipient receives the variant matching their language
    (project user.language for in-app; bot language, then project language, then Telegram's language for
    Telegram). Pictures are stored files: notifications keep only the short URL, Telegram gets the bytes once.
    """
    ann_id = announcement.get("id")
    try:
        from core.media import announcement_to_media
        if announcement_to_media(announcement) and ann_id:      # an old / scheduled announcement with a data: picture
            await db.announcements.update_one({"id": ann_id}, {"$set": {"image_url": announcement.get("image_url"),
                                                                        "translations": announcement.get("translations")}})
    except Exception as e:
        logger.warning(f"announcement picture conversion skipped: {e}")

    default_title = announcement.get("title") or ""
    default_message = announcement.get("message") or ""
    default_image = announcement.get("image_url")
    default_buttons = announcement.get("buttons") or []
    translations = announcement.get("translations") or None
    # Live counters for the admin window — created BEFORE the translation so the window shows its progress first.
    tg_rate, inapp_rate = _broadcast_rates()
    # Telegram speed from Админка → Объявления → «Скорость рассылки» (30/s free, paid broadcasts up to 1000/s)
    import broadcast_order as _bo
    tg_paid = False
    bo_settings = dict(_bo.DEFAULTS)
    try:
        bo_settings = await _bo.get_settings(db)
        tg_rate, tg_paid = _bo.tg_rate(bo_settings)
    except Exception as e:
        logger.warning(f"broadcast speed settings unavailable: {e}")
    now_iso = datetime.now(timezone.utc).isoformat()
    auto_on = announcement.get("auto_translate", True) is not False
    stats = {"telegram_total": 0, "sent": 0, "blocked": 0, "not_found": 0, "failed": 0,
             "in_app_total": 0, "in_app": 0, "telegram_status": "waiting", "in_app_status": "waiting",
             "status": "running", "started_at": now_iso, "finished_at": None, "updated_at": now_iso,
             "rate_tg": tg_rate, "rate_in_app": inapp_rate, "paid_broadcast": tg_paid, "channel": None, "auto_translated": [],
             "translation": {"status": "running" if auto_on else "off", "langs": {}, "source": None}}

    async def _save_stats():
        if ann_id:
            stats["updated_at"] = datetime.now(timezone.utc).isoformat()
            try:
                await db.announcements.update_one({"id": ann_id}, {"$set": {"delivery": dict(stats)}})
            except Exception as _e:
                logger.debug(f"announcement stats save failed: {_e}")

    # Every player gets the announcement in HIS language: the languages the admin did not fill are translated with
    # LibreTranslate (announcement_i18n.py; kept one day, so a retried broadcast does not translate again).
    # The admin can switch this off for an announcement («Автоперевод» in the form): then only his own variants go.
    _auto_langs = []
    tr_stats = stats["translation"]
    try:
        import announcement_i18n as _ai18n
        import translation_service as _ts
        tr_stats["source"] = _ai18n.source_lang(announcement, normalize=_normalize_broadcast_lang)
        if not auto_on:
            for _k in (translations or {}):
                tr_stats["langs"][_normalize_broadcast_lang(_k)] = "manual"
        elif not _ts.libretranslate_configured():
            tr_stats["status"] = "unavailable"
        else:
            tr_stats["langs"] = {l: "pending" for l in _ai18n.LANGS}
            await _save_stats()

            async def _tr_progress(lang, state):
                tr_stats["langs"][lang] = state
                tr_stats["current"] = lang if state == "running" else None
                await _save_stats()

            _manual = set((translations or {}).keys())
            _all = await _ai18n.auto_translate(db, announcement, normalize=_normalize_broadcast_lang, progress=_tr_progress)
            if _all:
                _auto_langs = sorted(set(_all.keys()) - {_normalize_broadcast_lang(k) for k in _manual})
                translations = _all
                announcement = {**announcement, "translations": _all}
            tr_stats["status"] = "failed" if any(v == "failed" for v in tr_stats["langs"].values()) and not _auto_langs else "done"
            tr_stats["current"] = None
    except Exception as e:
        tr_stats["status"] = "failed"
        tr_stats["error"] = str(e)[:200]
        logger.warning(f"announcement auto-translation skipped: {e}")
    stats["auto_translated"] = _auto_langs
    channel_lang = _normalize_broadcast_lang(announcement.get("channel_lang") or "") if announcement.get("channel_lang") \
        else (tr_stats.get("source") or "ru")
    if translations and channel_lang not in {_normalize_broadcast_lang(k) for k in translations}:
        stats["channel_lang_missing"] = channel_lang      # no variant in that language: the post falls back (en → ru)

    # Broadcast via WebSocket (raw announcement; clients pick their translation).
    await manager.broadcast({"type": "announcement", "data": announcement})

    def _variant_for(lang: str):
        """Resolve (title, message, image_url, buttons) for a given user lang."""
        if translations:
            # no variant in that language (auto-translation off / failed): the language the admin wrote in,
            # not English
            _keys = {_normalize_broadcast_lang(k) for k in translations}
            _src = _normalize_broadcast_lang(tr_stats.get("source") or "")
            if _normalize_broadcast_lang(lang) not in _keys and _src in _keys:
                lang = _src
            v = _pick_translation(translations, lang)
            return (
                (v.get("title") or "").strip() or default_title,
                v.get("message") or default_message,
                v.get("image_url") or default_image,
                v.get("buttons") or default_buttons,
            )
        return (default_title, default_message, default_image, default_buttons)

    def _tg_message(lang: str):
        v_title, v_message, v_image, v_buttons = _variant_for(lang)
        v_title = sanitize_html_for_telegram(v_title or "")
        v_message = sanitize_html_for_telegram(v_message or "")
        caption = f"<b>{v_title}</b>\n\n{v_message}" if v_title else v_message
        markup = {"inline_keyboard": [[{"text": b["text"], "url": b["url"]}] for b in v_buttons]} if v_buttons else None
        return caption, v_image, markup

    # Try to lazy-import the bot here so we set it up once for the whole fan-out.
    tg_bot = None
    try:
        from telegram_bot import get_telegram_bot, init_telegram_bot
        tg_bot = get_telegram_bot()
        if tg_bot is None and (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip():
            # The startup init failed or ran before the token was saved → without this the whole
            # Telegram part of the broadcast was silently skipped (telegram_total = 0).
            tg_bot = await init_telegram_bot(db)
            logger.info("Announcement: Telegram bot instance re-initialised for the fan-out")
    except Exception as e:
        logger.warning(f"Announcement: Telegram bot unavailable, only in-app delivery: {e}")
        tg_bot = None

    stats["telegram_status"] = "running" if tg_bot else "off"
    stats["in_app_status"] = "running"

    # ── recipients ────────────────────────────────────────────────────────
    try:
        stats["in_app_total"] = await db.users.count_documents({"id": {"$nin": [None, ""]}})
    except Exception:
        pass
    _tg_settings = {}
    channel_id = ""
    try:
        _tg_settings = await db.admin_settings.find_one({"type": "telegram_bot"}, {"_id": 0}) or {}
        channel_id = (_tg_settings.get("channel_id") or "").strip()
        if not channel_id:
            _gs = await db.game_settings.find_one({"type": "telegram_settings"}, {"_id": 0}) or {}
            channel_id = (_gs.get("channel_id") or "").strip()
    except Exception as e:
        logger.warning(f"Channel settings unavailable: {e}")
    tg_targets: Dict[str, list] = {}           # chat_id -> [bot language, project language, Telegram language]

    def _private_chat(cid: str) -> bool:
        # Personal chats with the bot only. Groups / supergroups / channels have NEGATIVE ids (-100…): the bot
        # gets into telegram_mappings from a group it was added to, e.g. the project's chat linked to the
        # channel — there the announcement used to appear twice: forwarded from the channel post AND sent again
        # as a broadcast message. The channel itself gets its one post above.
        return bool(cid) and not cid.startswith("-") and not cid.startswith("@")
    if tg_bot:
        try:
            async for m in db.telegram_mappings.find({}, {"_id": 0, "chat_id": 1, "language": 1, "tg_language_code": 1}):
                cid = str(m.get("chat_id") or "").strip()
                if cid.endswith(".0"):
                    cid = cid[:-2]
                if cid and _private_chat(cid) and not (tg_targets.get(cid) or [""])[0]:
                    # (a legacy duplicate row of the same chat without a language never hides the chosen one)
                    tg_targets[cid] = [m.get("language") or "", "", m.get("tg_language_code") or ""]
        except Exception as e:
            logger.warning(f"Announcement: bot subscribers unavailable: {e}")
        async for u in db.users.find({"telegram_chat_id": {"$nin": [None, ""]}}, {"_id": 0, "telegram_chat_id": 1, "language": 1}):
            cid = str(u.get("telegram_chat_id") or "").strip()
            if cid.endswith(".0"):
                cid = cid[:-2]
            if not cid or not _private_chat(cid):
                continue
            t = tg_targets.setdefault(cid, ["", "", ""])
            if not t[1]:
                t[1] = u.get("language") or ""
        if channel_id:
            tg_targets.pop(channel_id, None)
        stats["telegram_total"] = len(tg_targets)
    await _save_stats()

    _stop_reporter = asyncio.Event()
    stop_req = asyncio.Event()                          # «Остановить рассылку» in the admin window
    recorder = _bo.Recorder(ann_id)                     # each chat's result → tg_delivery (order of the next broadcast)

    async def _reporter():                              # counters → DB once a second; keep the lock alive
        _t0 = asyncio.get_event_loop().time()
        while not _stop_reporter.is_set() and asyncio.get_event_loop().time() - _t0 < 12 * 3600:
            try:
                await asyncio.wait_for(_stop_reporter.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                await _save_stats()
                await recorder.flush(db)
                if ann_id:
                    try:
                        await _broadcast_lock_refresh(ann_id)
                        if not stop_req.is_set():
                            d = await db.announcements.find_one({"id": ann_id}, {"_id": 0, "stop_requested": 1})
                            if d and d.get("stop_requested"):
                                stop_req.set()
                    except Exception:
                        pass
    _reporter_task = asyncio.create_task(_reporter())

    def _tg_error():
        """The last reason Telegram (or the network to it) gave for a failed send — shown in the admin window."""
        e = getattr(tg_bot, "last_error", None)
        if e:
            stats["tg_error"] = str(e)[:240]

    # The language of a player who never picked one (no `language` on the account): his Telegram language
    # (bot language, then Telegram's own), else the language the announcement was written in — not English.
    fallback_lang = _normalize_broadcast_lang(tr_stats.get("source") or "ru")
    tg_lang_by_chat: Dict[str, str] = {}
    try:
        async for m in db.telegram_mappings.find({}, {"_id": 0, "chat_id": 1, "language": 1, "tg_language_code": 1}):
            cid = str(m.get("chat_id") or "").strip()
            if cid.endswith(".0"):
                cid = cid[:-2]
            if cid and (m.get("language") or m.get("tg_language_code")):
                tg_lang_by_chat[cid] = m.get("language") or m.get("tg_language_code")
    except Exception as e:
        logger.debug(f"announcement: telegram languages unavailable: {e}")

    def _user_lang(user: dict) -> str:
        if user.get("language"):
            return user["language"]
        cid = str(user.get("telegram_chat_id") or "").strip()
        if cid.endswith(".0"):
            cid = cid[:-2]
        return tg_lang_by_chat.get(cid) or user.get("tg_language_code") or fallback_lang

    # ── in-app delivery: batches of `inapp_rate` accounts per second ─────
    async def _in_app():
        batch_n = max(1, int(round(inapp_rate)))
        loop = asyncio.get_event_loop()
        t_next = loop.time()
        chunk: list = []

        async def _flush(users):
            notifications = []
            for user in users:
                t_title, t_message, t_image, t_buttons = _variant_for(_user_lang(user))
                notifications.append({
                    "id": str(uuid.uuid4()), "user_id": user["id"], "title": t_title, "message": t_message,
                    "type": "announcement", "priority": "info", "image_url": t_image, "buttons": t_buttons,
                    "announcement_id": ann_id, "read": False, "telegram_sent": True, "created_at": now_iso,
                })
            if notifications:
                await db.notifications.insert_many(notifications)
                stats["in_app"] += len(notifications)
                for n in notifications:
                    try:
                        await manager.send_personal({"type": "notification_new", "notification": n}, n["user_id"])
                    except Exception:
                        pass

        try:
            cursor = db.users.find({"id": {"$nin": [None, ""]}}, {"_id": 0, "id": 1, "language": 1, "telegram_chat_id": 1,
                                                                 "tg_language_code": 1}).batch_size(500)
            async for user in cursor:
                if stop_req.is_set():
                    break
                if not user.get("id"):
                    continue
                chunk.append(user)
                if len(chunk) < batch_n:
                    continue
                wait = t_next - loop.time()
                if wait > 0:
                    await asyncio.sleep(wait)
                t_next = max(t_next, loop.time()) + 1.0
                await _flush(chunk)
                chunk = []
            if chunk and not stop_req.is_set():
                wait = t_next - loop.time()
                if wait > 0:
                    await asyncio.sleep(wait)
                await _flush(chunk)
            stats["in_app_status"] = "stopped" if stop_req.is_set() else "done"
        except Exception as e:
            stats["in_app_status"] = "failed"
            logger.error(f"Announcement in-app delivery failed: {e}", exc_info=True)

    # ── Telegram delivery: one message per chat, smooth pace, ≤20 in flight ──
    async def _telegram():
        if not tg_bot:
            return
        # Telegram unreachable from this server (blocked network / no proxy): say so at once instead of trying
        # every chat for an hour; the in-app part goes on as usual
        ping = getattr(tg_bot, "ping", None)
        if ping:
            try:
                ok_ping, why = await ping()
            except Exception as e:
                ok_ping, why = False, str(e)[:200]
            if not ok_ping:
                stats["telegram_status"] = "failed"; stats["tg_error"] = why; stats["failed"] = stats["telegram_total"]
                logger.error(f"Announcement: Telegram is unreachable, the Telegram part is skipped: {why}")
                return
        # the channel post (once, in the language the admin chose in the form; by default the language he wrote
        # in) — inside the Telegram part, so a slow / unreachable Telegram never holds up the in-app notifications
        if channel_id:
            stats["telegram_stage"] = "channel"
            stats["channel_lang"] = channel_lang
            try:
                c_caption, c_image, c_markup = _tg_message(channel_lang)
                ok = await asyncio.wait_for(
                    _tg_send_announcement(tg_bot, channel_id, c_caption, c_image, c_markup, public_url=_public_media_url(c_image)),
                    timeout=90)
                stats["channel"] = "sent" if ok else "failed"
                if ok:
                    logger.info(f"Announcement posted to channel {channel_id}")
                else:
                    _tg_error()
                    logger.warning(f"Channel post to {channel_id} failed: {getattr(tg_bot, 'last_error', '')}")
            except asyncio.TimeoutError:
                stats["channel"] = "failed"; stats["tg_error"] = "Telegram не ответил за 90 с при публикации в канал"
                logger.warning(f"Channel post to {channel_id} timed out")
            except Exception as e:
                stats["channel"] = "failed"; stats["tg_error"] = str(e)[:240]
                logger.warning(f"Failed to post announcement to channel {channel_id}: {e}")
        stats["telegram_stage"] = "users"
        try:
            from telegram_bot import PAID_BROADCAST as _PAID
            _PAID.set(bool(tg_paid))                   # this task and the sends it starts
        except Exception:
            pass
        # Order from the previous broadcasts: new chats and those who received the last one first, the chats that
        # blocked the bot last (their refusals still take Telegram's 30/s, so they must not slow the others).
        try:
            hist = await _bo.history(db, tg_targets.keys())
        except Exception as e:
            logger.warning(f"broadcast history unavailable: {e}")
            hist = {}
        ordered = _bo.order(tg_targets.keys(), hist, dead_last=bo_settings.get("dead_last", True) is not False)
        an = _bo.new_analysis(hist, ordered)
        an["rate_start"] = an["rate_end"] = round(tg_rate, 1); an["paid"] = bool(tg_paid)
        stats["analysis"] = an
        loop0 = asyncio.get_event_loop()
        t_users0 = loop0.time()
        hits0 = getattr(type(tg_bot), "rate_limit_hits", 0)
        rate_now = {"per_msg": 1.0 / tg_rate, "hits": hits0}
        base_per_msg = 1.0 / tg_rate
        attempts = {"n": 0}
        sem = asyncio.Semaphore(max(20, min(200, int(tg_rate))))
        cache: Dict[str, tuple] = {}
        retry_later: list = []                          # chats that hit a temporary error (429, network) — once more at the end

        net_fail = {"n": 0}
        tg_gone = asyncio.Event()

        async def _send_one(cid: str, langs: list, final: bool):
            if stop_req.is_set() or tg_gone.is_set():
                return
            lang = langs[0] or langs[1] or langs[2] or fallback_lang
            msg = cache.get(lang)
            if msg is None:
                msg = cache[lang] = _tg_message(lang)
            caption, image, markup = msg
            try:
                # one chat may never block the broadcast: at most 60 s for all of its attempts
                ok = await asyncio.wait_for(
                    _tg_send_announcement(tg_bot, cid, caption, image, markup, public_url=_public_media_url(image)), timeout=60)
            except asyncio.TimeoutError:
                ok = False; stats["tg_error"] = "Telegram не отвечает (ожидание > 60 с)"
            except Exception as e:
                logger.warning(f"Failed to send announcement to {cid}: {e}")
                ok = False; stats["tg_error"] = str(e)[:240]
            attempts["n"] += 1
            grp = (hist.get(cid) or {}).get("group", "new")
            if grp != "blocked" and not final:
                an["main_done"] += 1
                if an["main_done"] >= an["main_total"] and an["main_done_sec"] is None:
                    an["main_done_sec"] = round(asyncio.get_event_loop().time() - t_users0, 1)
                    stats["telegram_stage"] = "dead_tail"
            if ok:
                stats["sent"] += 1
                net_fail["n"] = 0
                _bo.note(an, grp, "sent")
                recorder.add(cid, "ok")
            else:
                if str(getattr(tg_bot, "last_error", "") or "").startswith("нет ответа") or "не отвечает" in str(stats.get("tg_error", "")):
                    net_fail["n"] += 1
                    if net_fail["n"] >= 30:                  # the connection to Telegram is gone: stop the Telegram part
                        tg_gone.set()
                kind = getattr(tg_bot, "last_failure", {}).get(str(cid), "error")
                if kind not in ("blocked", "not_found") and not final and not tg_gone.is_set() and not stop_req.is_set():
                    retry_later.append((cid, langs))   # counted after the second try
                    return
                stats["blocked" if kind == "blocked" else "not_found" if kind == "not_found" else "failed"] += 1
                _bo.note(an, grp, kind if kind in ("blocked", "not_found") else "failed")
                recorder.add(cid, kind if kind in ("blocked", "not_found") else "error",
                             getattr(tg_bot, "last_failure_detail", {}).get(str(cid)) if kind == "blocked" else None)
                if kind not in ("blocked", "not_found"):
                    _tg_error()
                else:
                    # the exact reason, for the admin window (who really blocked the bot, whose account is deleted,
                    # who never allowed the bot to write) and kept on the chat for later
                    det = getattr(tg_bot, "last_failure_detail", {}).get(str(cid)) or ("not_found" if kind == "not_found" else "forbidden")
                    bd = stats.setdefault("blocked_detail", {})
                    bd[det] = bd.get(det, 0) + 1
                    try:
                        await db.telegram_mappings.update_one({"chat_id": cid}, {"$set": {
                            "delivery_state": det, "delivery_state_at": datetime.now(timezone.utc).isoformat()}})
                    except Exception as _e:
                        logger.debug(f"delivery state of {cid}: {_e}")

        try:
            items = [(c, tg_targets[c]) for c in ordered]
            if an["main_total"] == 0:
                an["main_done_sec"] = 0.0
                stats["telegram_stage"] = "dead_tail"
            import time as _time
            loop = asyncio.get_event_loop()

            async def _dispatch(seq, final):
                """One send every 1/rate s, in order; ≤ sem sends in flight. Telegram 429 «wait N s» → the whole
                broadcast waits N s and then goes ~15% slower."""
                next_t = loop.time()
                running = set()
                for cid, langs in seq:
                    if stop_req.is_set() or tg_gone.is_set():
                        break
                    hits = getattr(type(tg_bot), "rate_limit_hits", 0)
                    if hits > rate_now["hits"]:
                        rate_now["hits"] = hits
                        rate_now["per_msg"] = min(1.0, rate_now["per_msg"] * 1.15)
                        rate_now["changed"] = loop.time()
                        an["rate_limited"] = hits - hits0
                        an["rate_end"] = round(1.0 / rate_now["per_msg"], 1)
                        stats["rate_tg"] = an["rate_end"]
                    elif rate_now["per_msg"] > base_per_msg and loop.time() - rate_now.get("changed", 0) > 10:
                        # 10 s without a 429: back up by 5% towards the set speed
                        rate_now["per_msg"] = max(base_per_msg, rate_now["per_msg"] / 1.05)
                        rate_now["changed"] = loop.time()
                        an["rate_end"] = round(1.0 / rate_now["per_msg"], 1)
                        stats["rate_tg"] = an["rate_end"]
                    pause = getattr(type(tg_bot), "pause_until", 0.0) - _time.monotonic()
                    if pause > 0:
                        next_t = max(next_t, loop.time() + pause)
                    wait = next_t - loop.time()
                    if wait > 0:
                        await asyncio.sleep(wait)
                    next_t = max(next_t, loop.time() - 1.0) + rate_now["per_msg"]   # ≤ 1 s of catch-up burst
                    await sem.acquire()
                    t = asyncio.create_task(_send_one(cid, langs, final))
                    running.add(t)
                    t.add_done_callback(lambda _t: (sem.release(), running.discard(_t)))
                if running:
                    await asyncio.gather(*list(running), return_exceptions=True)

            await _dispatch(items, final=False)
            if retry_later and not stop_req.is_set() and not tg_gone.is_set():
                stats["telegram_stage"] = "retry"
                an["retried"] = len(retry_later)
                await _dispatch(list(retry_later), final=True)
            if tg_gone.is_set():
                stats["telegram_status"] = "failed"
                stats["failed"] = stats["telegram_total"] - stats["sent"] - stats["blocked"] - stats["not_found"]
                stats["tg_error"] = "связь с Telegram пропала (30 ошибок подряд) — Telegram-часть остановлена. " + str(stats.get("tg_error") or "")
            else:
                stats["telegram_status"] = "stopped" if stop_req.is_set() else "done"
        except Exception as e:
            stats["telegram_status"] = "failed"
            logger.error(f"Announcement Telegram delivery failed: {e}", exc_info=True)
        finally:
            try:
                _bo.finish(an, t_users0, asyncio.get_event_loop().time(), attempts["n"], stats["sent"])
                await recorder.flush(db)
            except Exception as e:
                logger.warning(f"broadcast analysis failed: {e}")

    try:
        await asyncio.gather(_in_app(), _telegram())
    finally:
        stats["status"] = "stopped" if stop_req.is_set() else "done"
        stats["finished_at"] = datetime.now(timezone.utc).isoformat()
        _stop_reporter.set()
        try:
            await _reporter_task
        except Exception:
            pass
        await _save_stats()
    logger.info(
        f"Announcement fan-out complete: in-app {stats['in_app']}/{stats['in_app_total']}, "
        f"Telegram {stats['sent']}/{stats['telegram_total']} "
        f"(blocked {stats['blocked']}, not found {stats['not_found']}, failed {stats['failed']})"
    )


@admin_router.post("/announcement")
async def admin_create_announcement(
    payload: AnnouncementPayload,
    admin: User = Depends(get_admin_user),
):
    """Create announcement. Either publishes immediately (default) or schedules
    it for a future MSK time via `scheduled_at` (ISO UTC).

    Supports single-language mode (top-level `title`/`message`/`image_url`/
    `buttons`) or multi-language mode (a dict of language variants under
    `translations`, each with the same shape). Multi-language mode delivers the
    matching variant to each user based on their profile / bot language.
    """
    title = (payload.title or "").strip()
    message = (payload.message or "").strip()

    # Validate translations first so we don't require a top-level `message`
    # when the admin only filled per-language variants.
    translations_out: Optional[Dict[str, dict]] = None
    if payload.translations:
        translations_out = {}
        for lang_code, tr in payload.translations.items():
            norm_code = _normalize_broadcast_lang(lang_code)
            t_title = (tr.title or "").strip()
            t_msg = (tr.message or "").strip()
            if not t_msg:
                raise HTTPException(status_code=400, detail=f"Message is required for language {lang_code}")
            t_img = (tr.image_url or "").strip() or None
            t_buttons = []
            for b in (tr.buttons or [])[:8]:
                bt = (b.text or "").strip()
                bu = (b.url or "").strip()
                if bt and bu:
                    t_buttons.append({"text": bt[:60], "url": bu[:200]})
            translations_out[norm_code] = {
                "title": t_title,
                "message": t_msg,
                "image_url": t_img,
                "buttons": t_buttons,
            }
        # Use the first variant as the top-level default (for legacy consumers
        # and for the admin list view that shows one preview per announcement).
        if not message:
            first = next(iter(translations_out.values()))
            message = first.get("message") or ""
            if not title:
                title = first.get("title") or ""

    if not message:
        raise HTTPException(status_code=400, detail="Message is required")

    image_url = (payload.image_url or "").strip() or None
    # Sanitize buttons — drop empty rows, cap at 8 to keep the keyboard sane.
    buttons = []
    for b in (payload.buttons or [])[:8]:
        bt = (b.text or "").strip()
        bu = (b.url or "").strip()
        if bt and bu:
            buttons.append({"text": bt[:60], "url": bu[:200]})

    # Determine if this is a scheduled publish (future time) or publish-now.
    scheduled_at = None
    is_scheduled = False
    if payload.scheduled_at:
        try:
            sched_dt = datetime.fromisoformat(payload.scheduled_at.replace("Z", "+00:00"))
            if sched_dt.tzinfo is None:
                sched_dt = sched_dt.replace(tzinfo=timezone.utc)
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid scheduled_at")
        # A time in the past used to publish the announcement AT ONCE without a word — now it is refused
        # (a minute of slack for the clock of the admin's device; such a one goes out on the next minute).
        if sched_dt < datetime.now(timezone.utc) - timedelta(minutes=1):
            _msk = sched_dt.astimezone(timezone(timedelta(hours=3))).strftime("%d.%m.%Y %H:%M")
            raise HTTPException(status_code=400, detail=f"Время публикации {_msk} МСК уже прошло — выберите время позже")
        is_scheduled = True
        scheduled_at = sched_dt.astimezone(timezone.utc).isoformat(timespec="seconds")

    announcement_id = str(uuid.uuid4())
    announcement = {
        "id": announcement_id,
        "title": title,
        "message": message,
        "lang": payload.lang or "all",
        "image_url": image_url,
        "buttons": buttons,
        "translations": translations_out,
        "auto_translate": bool(payload.auto_translate),
        "channel_lang": _normalize_broadcast_lang(payload.channel_lang) if (payload.channel_lang or "").strip() else None,
        "status": "scheduled" if is_scheduled else "published",
        "scheduled_at": scheduled_at,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    # pictures pasted as data: URIs are stored as files (the announcement and every notification keep a short URL)
    try:
        from core.media import announcement_to_media
        announcement_to_media(announcement)
    except Exception as e:
        logger.warning(f"announcement picture conversion skipped: {e}")

    if not is_scheduled:
        # Run the fan-out in the BACKGROUND (a big audience takes minutes; the reverse proxy would cut a long
        # request). Only one fan-out at a time across all server processes: the lock is taken BEFORE the
        # announcement is saved, so a second click gets 409 and nothing is published twice.
        if _broadcast_active or not await _broadcast_lock_take(announcement_id):
            raise HTTPException(
                status_code=409,
                detail="Рассылка уже выполняется — дождитесь её завершения перед отправкой новой.",
            )
        announcement["published_at"] = announcement["created_at"]
        announcement["delivery"] = {"status": "starting", "telegram_total": 0, "sent": 0, "blocked": 0, "not_found": 0,
                                    "failed": 0, "in_app_total": 0, "in_app": 0, "started_at": announcement["created_at"],
                                    "telegram_status": "waiting", "in_app_status": "waiting",
                                    "translation": {"status": "running" if payload.auto_translate else "off", "langs": {}}}
        try:
            await db.announcements.insert_one(announcement.copy())
        except Exception:
            await _broadcast_lock_release(announcement_id)
            raise
        await long_jobs.start(db, "announcement", ann_id=announcement_id)
    else:
        # Insert a copy so Mongo doesn't mutate `_id` into the response object.
        await db.announcements.insert_one(announcement.copy())

    return announcement


@admin_router.delete("/announcement/{announcement_id}")
async def admin_delete_announcement(announcement_id: str, admin: User = Depends(get_admin_user)):
    """Delete an announcement. Used to cancel a scheduled (unpublished) one."""
    res = await db.announcements.delete_one({"id": announcement_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Announcement not found")
    return {"success": True}


# Lightweight image upload endpoint — admin-only. Stores as data URI in DB
# (or returns a static URL if S3 is configured). Keeps things simple: announcements
# accept either an `image_url` produced by this endpoint or any external URL.
@admin_router.post("/announcement/upload-image")
async def admin_upload_announcement_image(
    file: UploadFile = File(...),
    admin: User = Depends(get_admin_user),
):
    """Upload an image and return a public-ish URL/data-URI usable as announcement image.
    Accepts multipart/form-data with field `file`. ≤ 2 MB. Returns `{url}`.

    F11 hardening: verify magic-bytes to reject files whose content doesn't
    match the declared image/* content-type.
    """
    import base64 as _b64
    if not file:
        raise HTTPException(status_code=400, detail="file is required (multipart)")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="empty file")
    if len(data) > 2 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Image must be ≤ 2 MB")
    ctype = (file.content_type or "image/png").lower()
    if not ctype.startswith("image/"):
        raise HTTPException(status_code=400, detail=f"Only image/* uploads are allowed (got {ctype})")
    # F11: magic-byte check. Accept PNG, JPEG, WEBP, GIF.
    head = data[:12]
    is_image = (
        head.startswith(b"\x89PNG\r\n\x1a\n")
        or head[:3] == b"\xff\xd8\xff"
        or head[:6] in (b"GIF87a", b"GIF89a")
        or (head[:4] == b"RIFF" and head[8:12] == b"WEBP")
    )
    if not is_image:
        raise HTTPException(
            status_code=400,
            detail="Файл не является изображением (проверка сигнатуры)",
        )
    from core.media import save_image, sniff_mime
    ctype = sniff_mime(data) or ctype
    url = save_image(data, ctype)          # stored once; the announcement and notifications keep only this URL
    return {"url": url, "size": len(data), "content_type": ctype}


@api_router.get("/media/announcements/{name}")
async def announcement_media_file(name: str):
    """Pictures of announcements (public: shown in notifications, fetched by Telegram for link previews)."""
    from fastapi.responses import FileResponse
    from core.media import local_file, MIME
    f = local_file(f"/api/media/announcements/{name}")
    if f is None:
        raise HTTPException(status_code=404, detail="not found")
    return FileResponse(f, media_type=MIME.get(f.suffix.lstrip("."), "image/png"),
                        headers={"Cache-Control": "public, max-age=31536000, immutable", "Access-Control-Allow-Origin": "*"})


@admin_router.post("/announcement/{announcement_id}/stop")
async def admin_announcement_stop(announcement_id: str, admin: User = Depends(get_admin_user)):
    """Stop a running broadcast: whoever runs it sees the flag within a second, stops sending and frees the lock.
    Those who already got it keep it."""
    r = await db.announcements.update_one({"id": announcement_id}, {"$set": {"stop_requested": True}})
    if not r.matched_count:
        raise HTTPException(status_code=404, detail="Announcement not found")
    # a broadcast that no process runs any more (server restarted): free the lock right away
    lock = await db.admin_settings.find_one({"type": "broadcast_lock"}, {"_id": 0}) or {}
    try:
        stale = lock.get("announcement_id") == announcement_id and (not lock.get("until") or
                datetime.fromisoformat(lock["until"]) < datetime.now(timezone.utc))
    except Exception:
        stale = False
    if stale:
        await _broadcast_lock_release(announcement_id)
    return {"ok": True}


@admin_router.get("/broadcast-speed")
async def admin_broadcast_speed(admin: User = Depends(get_admin_user)):
    """Telegram broadcast speed + what the previous broadcasts learned about the bot's chats."""
    import broadcast_order as _bo
    s = await _bo.get_settings(db)
    rate, paid = _bo.tg_rate(s)
    counts = {"ok": 0, "blocked": 0, "not_found": 0, "error": 0}
    try:
        async for r in db.tg_delivery.aggregate([{"$group": {"_id": "$state", "n": {"$sum": 1}}}]):
            if r["_id"] in counts:
                counts[r["_id"]] = r["n"]
    except Exception as e:
        logger.debug(f"tg_delivery counts: {e}")
    last = await db.announcements.find_one({"delivery.analysis": {"$exists": True}}, {"_id": 0, "id": 1, "title": 1, "delivery": 1},
                                           sort=[("created_at", -1)])
    return {**s, "rate": rate, "paid_on": paid, "free_max": _bo.FREE_MAX, "paid_max": _bo.PAID_MAX, "known": counts,
            "last": {"id": last.get("id"), "title": last.get("title"), "finished_at": (last.get("delivery") or {}).get("finished_at"),
                     "analysis": (last.get("delivery") or {}).get("analysis"), "sent": (last.get("delivery") or {}).get("sent"),
                     "total": (last.get("delivery") or {}).get("telegram_total")} if last else None}


@admin_router.put("/broadcast-speed")
async def admin_broadcast_speed_save(body: Dict[str, Any] = Body(...), admin: User = Depends(get_admin_user)):
    import broadcast_order as _bo
    try:
        s = await _bo.save_settings(db, body or {})
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Неверное значение скорости")
    try:
        await db.admin_audit_log.insert_one({"id": str(uuid.uuid4()), "action": "broadcast_speed", "admin": admin.email,
                                             "details": {k: s.get(k) for k in ("tg_per_sec", "paid", "paid_per_sec", "dead_last")},
                                             "created_at": datetime.now(timezone.utc).isoformat()})
    except Exception:
        pass
    rate, paid = _bo.tg_rate(s)
    return {**s, "rate": rate, "paid_on": paid}


@admin_router.get("/announcement/{announcement_id}/delivery")
async def admin_announcement_delivery(announcement_id: str, texts: int = 0, admin: User = Depends(get_admin_user)):
    """Live delivery counters of one announcement (polled by the admin window while the broadcast runs).
    `texts=1` also returns the text of every language (the admin's variants + the auto-translations kept a day)."""
    doc = await db.announcements.find_one({"id": announcement_id}, {"_id": 0, "id": 1, "title": 1, "delivery": 1, "status": 1,
                                                                    "stop_requested": 1, "channel_lang": 1, "auto_translate": 1,
                                                                    **({"translations": 1, "message": 1} if texts else {})})
    if not doc:
        raise HTTPException(status_code=404, detail="Announcement not found")
    d = dict(doc.get("delivery") or {})
    # a fan-out whose counters stopped moving for a minute was cut by a server restart
    if d.get("status") in ("running", "starting"):
        try:
            last = datetime.fromisoformat((d.get("updated_at") or d.get("started_at") or "").replace("Z", "+00:00"))
            if (datetime.now(timezone.utc) - last).total_seconds() > 60:
                d["status"] = "interrupted"
        except Exception:
            pass
    d["stop_requested"] = bool(doc.get("stop_requested"))
    out = {"id": doc["id"], "title": doc.get("title"), "status": doc.get("status"), "delivery": d,
           "channel_lang": doc.get("channel_lang"), "auto_translate": doc.get("auto_translate", True) is not False}
    if texts:
        import announcement_i18n as _ai18n
        tr = {_normalize_broadcast_lang(k): v for k, v in (doc.get("translations") or {}).items() if v}
        for k, v in (await _ai18n.cached_translations(db, announcement_id)).items():
            tr.setdefault(k, v)
        src = (d.get("translation") or {}).get("source")
        if src and src not in tr:
            tr[src] = {"title": doc.get("title") or "", "message": doc.get("message") or ""}
        out["texts"] = {k: {"title": (v or {}).get("title") or "", "message": (v or {}).get("message") or ""}
                        for k, v in tr.items()}
    return out


@admin_router.get("/announcements")
async def admin_get_announcements(limit: int = 50, skip: int = 0, admin: User = Depends(get_admin_user)):
    """List announcements (newest first), paginated.

    The admin list only needs title/message/status/dates, so we EXCLUDE the
    heavy per-language ``translations`` blob from the payload — this is what made
    the response slow to load. ``total`` lets the UI show a "показать все" button
    without pulling every document up front (the panel loads just the latest one).
    """
    limit = max(1, min(int(limit or 50), 100))
    skip = max(0, int(skip or 0))
    total = await db.announcements.count_documents({})
    announcements = (
        await db.announcements
        .find({}, {"_id": 0, "translations": 0})
        .sort("created_at", -1)
        .skip(skip)
        .limit(limit)
        .to_list(limit)
    )
    return {"announcements": announcements, "total": total}
