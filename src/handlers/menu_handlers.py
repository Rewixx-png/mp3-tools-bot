"""
Main menu callbacks (`m:*`) and default user settings pending inputs
(default artist, title, cover image, instructions, and My Files history).
"""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import settings
from ..rich import extract_first_photo_file_id
from ..tg_api import UploadFile
from ..ui.menus import (
    build_instruction_forward_without_bot,
    build_instruction_how_to_use,
    build_instructions_menu,
    build_my_files_menu,
    build_settings_menu,
    build_settings_prompt,
    build_start_menu,
)
from .app import BotApp
from .media_extract import detect_media_payload, extract_photo_file_id, normalize_cover_image


async def handle_menu_pending_input(
    app: BotApp,
    msg: dict[str, Any],
    user_id: int,
    chat_id: int,
    action: str,
    menu_chat_id: int | None,
    menu_msg_id: int | None,
) -> bool:
    if detect_media_payload(msg):
        await app.db.set_menu_pending(user_id, None)
        return False

    if action in ("set_art", "set_tit"):
        text = (msg.get("text") or "").strip()
        if not text:
            await app.api.send_message(chat_id, "Пришлите текст или нажмите «⬅️ Назад».")
            return True
        trimmed = text[: settings.MAX_TAG_TEXT_LEN]
        if action == "set_art":
            user_cfg = await app.db.update_user_settings(user_id, default_artist=trimmed)
        else:
            user_cfg = await app.db.update_user_settings(user_id, default_title=trimmed)
        await app.db.set_menu_pending(user_id, None)
        await app.api.delete_message(chat_id, int(msg["message_id"]))
        if menu_chat_id and menu_msg_id:
            await app.api.edit_rich_message(menu_chat_id, menu_msg_id, build_settings_menu(user_cfg))
        else:
            await app.api.send_rich_message(chat_id, build_settings_menu(user_cfg))
        return True

    if action == "set_cov":
        file_id = extract_photo_file_id(msg)
        if not file_id:
            await app.api.send_message(chat_id, "Пришлите картинку (фото) или нажмите «⬅️ Назад».")
            return True

        raw_dl = app.config.tmp_dir / f"defcov_{user_id}_{uuid.uuid4().hex[:6]}"
        dest_jpg = app.config.files_dir / str(user_id) / "default_cover.jpg"
        try:
            await app.api.download_file(file_id, raw_dl)
            normalize_cover_image(raw_dl, dest_jpg)
        finally:
            raw_dl.unlink(missing_ok=True)

        user_cfg = await app.db.update_user_settings(
            user_id,
            default_cover_path=str(dest_jpg),
            default_cover_file_id=None,
        )
        await app.db.set_menu_pending(user_id, None)
        await app.api.delete_message(chat_id, int(msg["message_id"]))
        if menu_chat_id and menu_msg_id:
            await app.api.edit_rich_message(menu_chat_id, menu_msg_id, build_settings_menu(user_cfg))
        else:
            await app.api.send_rich_message(chat_id, build_settings_menu(user_cfg))
        return True

    return False


async def handle_menu_callback(
    app: BotApp,
    cb_id: str,
    data: str,
    user_id: int,
    chat_id: int,
    message_id: int,
) -> None:
    parts = data.split(":")
    action = parts[1] if len(parts) > 1 else "home"

    if action == "home":
        await app.db.set_menu_pending(user_id, None)
        await app.api.answer_callback_query(cb_id)
        await app.api.edit_rich_message(chat_id, message_id, build_start_menu())
        return

    if action == "help":
        sub = parts[2] if len(parts) > 2 else ""
        await app.api.answer_callback_query(cb_id)
        if sub == "use":
            rm = build_instruction_how_to_use()
        elif sub == "fwd":
            rm = build_instruction_forward_without_bot()
        else:
            rm = build_instructions_menu()
        await app.api.edit_rich_message(chat_id, message_id, rm)
        return

    if action == "set":
        sub = parts[2] if len(parts) > 2 else ""
        user_cfg = await app.db.get_user_settings(user_id)
        await app.api.answer_callback_query(cb_id)

        if sub == "":
            await app.db.set_menu_pending(user_id, None)
            await app.api.edit_rich_message(chat_id, message_id, build_settings_menu(user_cfg))
            return

        if sub in ("art", "tit"):
            await app.db.set_menu_pending(user_id, f"set_{sub}", chat_id, message_id)
            await app.api.edit_rich_message(chat_id, message_id, build_settings_prompt(sub, user_cfg))
            return

        if sub == "cov":
            await app.db.set_menu_pending(user_id, "set_cov", chat_id, message_id)
            files = None
            cover_media = None
            if user_cfg.default_cover_file_id:
                cover_media = user_cfg.default_cover_file_id
            elif user_cfg.default_cover_path and Path(user_cfg.default_cover_path).exists():
                cover_media = "attach://cover"
                files = {"cover": UploadFile(Path(user_cfg.default_cover_path), "cover.jpg", "image/jpeg")}
            edited = await app.api.edit_rich_message(
                chat_id,
                message_id,
                build_settings_prompt("cov", user_cfg, cover_media=cover_media),
                files=files,
            )
            if files and edited:
                fid = extract_first_photo_file_id(edited)
                if fid:
                    await app.db.update_user_settings(user_id, default_cover_file_id=fid)
            return

        if sub == "clr_art":
            user_cfg = await app.db.update_user_settings(user_id, default_artist=None)
            await app.db.set_menu_pending(user_id, None)
            await app.api.edit_rich_message(chat_id, message_id, build_settings_menu(user_cfg))
            return

        if sub == "clr_tit":
            user_cfg = await app.db.update_user_settings(user_id, default_title=None)
            await app.db.set_menu_pending(user_id, None)
            await app.api.edit_rich_message(chat_id, message_id, build_settings_menu(user_cfg))
            return

        if sub == "clr_cov":
            if user_cfg.default_cover_path:
                Path(user_cfg.default_cover_path).unlink(missing_ok=True)
            user_cfg = await app.db.update_user_settings(
                user_id, default_cover_path=None, default_cover_file_id=None
            )
            await app.db.set_menu_pending(user_id, None)
            await app.api.edit_rich_message(chat_id, message_id, build_settings_menu(user_cfg))
            return

    if action == "files":
        page = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
        await app.db.set_menu_pending(user_id, None)
        await app.api.answer_callback_query(cb_id)
        ps = settings.FILES_PAGE_SIZE
        recs, total = await app.db.list_user_files(user_id, offset=page * ps, limit=ps)
        await app.api.edit_rich_message(chat_id, message_id, build_my_files_menu(recs, total, page, page_size=ps))
        return

    if action == "open" and len(parts) > 2 and parts[2].isdigit():
        rec = await app.db.get_media_file(int(parts[2]))
        if not rec or rec.user_id != user_id or not Path(rec.local_path).exists():
            await app.api.answer_callback_query(cb_id, "Файл больше недоступен", show_alert=True)
            return
        await app.api.answer_callback_query(cb_id)
        await app.open_editor_for_record(
            user_id=user_id, chat_id=chat_id, rec=rec, replace_message_id=message_id
        )
        return

    await app.api.answer_callback_query(cb_id)
