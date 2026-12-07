"""
Top-level Telegram Update dispatcher.

Delegates specialized work to:
  - `media_extract.py`: incoming media detection (standard + Rich Messages) & upload ingestion
  - `menu_handlers.py`: /start, /help, /settings, /files, and default settings input
  - `editor_callbacks.py`: Video (`v:*`) and Audio (`a:*`) editor callbacks & pending inputs
"""
from __future__ import annotations

import logging
from typing import Any

import settings
from ..ui.menus import (
    build_instructions_menu,
    build_my_files_menu,
    build_settings_menu,
    build_start_menu,
)
from .app import BotApp
from .editor_callbacks import (
    handle_audio_callback,
    handle_session_pending_input,
    handle_video_callback,
)
from .media_extract import detect_media_payload, handle_media_upload
from .menu_handlers import handle_menu_callback, handle_menu_pending_input

log = logging.getLogger(__name__)

# Backward-compatible alias
_detect_media_payload = detect_media_payload


async def handle_update(app: BotApp, update: dict[str, Any]) -> None:
    try:
        if "callback_query" in update:
            await _handle_callback(app, update["callback_query"])
        elif "message" in update:
            await _handle_message(app, update["message"])
    except Exception:
        log.exception("Unhandled error processing update %s", update.get("update_id"))


async def _handle_message(app: BotApp, msg: dict[str, Any]) -> None:
    chat = msg.get("chat") or {}
    if chat.get("type") != "private":
        return
    user = msg.get("from") or {}
    user_id = int(user.get("id", 0))
    chat_id = int(chat.get("id", 0))
    if not user_id or not chat_id:
        return

    text = (msg.get("text") or "").strip()

    # 1. Commands always take precedence and reset pending input states
    if text.startswith("/"):
        cmd = text.split()[0].split("@")[0].lower()
        await app.db.clear_user_pending_inputs(user_id)
        if cmd == "/start":
            await app.api.send_rich_message(chat_id, build_start_menu())
            return
        if cmd == "/help":
            await app.api.send_rich_message(chat_id, build_instructions_menu())
            return
        if cmd == "/settings":
            user_cfg = await app.db.get_user_settings(user_id)
            await app.api.send_rich_message(chat_id, build_settings_menu(user_cfg))
            return
        if cmd == "/files":
            ps = settings.FILES_PAGE_SIZE
            recs, total = await app.db.list_user_files(user_id, offset=0, limit=ps)
            await app.api.send_rich_message(chat_id, build_my_files_menu(recs, total, 0, page_size=ps))
            return

    # 2. Check pending menu input (default settings: artist / title / cover)
    menu_action, menu_chat_id, menu_msg_id = await app.db.get_menu_pending(user_id)
    if menu_action:
        handled = await handle_menu_pending_input(
            app, msg, user_id, chat_id, menu_action, menu_chat_id, menu_msg_id
        )
        if handled:
            return

    # 3. Check pending editor input (trim / bassboost / stretch / fade / underwater / tags / replace_audio)
    pending_sess = await app.db.get_pending_session(user_id)
    if pending_sess:
        handled = await handle_session_pending_input(app, msg, pending_sess)
        if handled:
            return

    # 4. New incoming media upload (standard or forwarded Rich Message)
    detected = detect_media_payload(msg)
    if detected:
        await handle_media_upload(app, msg, user_id, chat_id, detected)
        return

    # 5. Friendly hint on plain text when nothing is pending
    if text:
        await app.api.send_rich_message(chat_id, build_start_menu())


async def _handle_callback(app: BotApp, cb: dict[str, Any]) -> None:
    cb_id = str(cb["id"])
    data = str(cb.get("data") or "")
    user_id = int((cb.get("from") or {}).get("id", 0))
    msg = cb.get("message") or {}
    chat_id = int((msg.get("chat") or {}).get("id", 0))
    message_id = int(msg.get("message_id", 0))

    if not data or not chat_id or not message_id:
        await app.api.answer_callback_query(cb_id)
        return

    if data == "delmsg":
        await app.api.answer_callback_query(cb_id)
        await app.api.delete_message(chat_id, message_id)
        return

    if data.startswith("m:"):
        await handle_menu_callback(app, cb_id, data, user_id, chat_id, message_id)
        return

    if data.startswith("v:"):
        await handle_video_callback(app, cb_id, data, user_id, chat_id, message_id)
        return

    if data.startswith("a:"):
        await handle_audio_callback(app, cb_id, data, user_id, chat_id, message_id)
        return

    await app.api.answer_callback_query(cb_id)
