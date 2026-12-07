"""
Central Update router handling:
  - Commands: /start, /files, /settings, /help
  - Incoming media uploads: audio, voice, video, video_note, audio/video documents
  - Pending inputs: trim intervals, custom bassboost, track artist/title/cover,
    replacement audio for video, default settings artist/title/cover
  - Callback queries for Main Menu (`m:*`), Video Editor (`v:*`), Audio Editor (`a:*`), and `delmsg`
"""
from __future__ import annotations

import logging
import uuid
from pathlib import Path
from typing import Any

from PIL import Image

from ..db import EditorSession
from ..media.filters import (
    AUDIO_8D_MAP,
    BASSBOOST_DRIVE_ORDER,
    BASSBOOST_WIDTH_ORDER,
    CIRCLE_ALIGN_LABELS,
    CIRCLE_BG_LABELS,
    CIRCLE_FIT_LABELS,
    DEFAULT_FADE_SEC,
    MASTERING_MAP,
    SLOWED_MAP,
    UNDERWATER_MAP,
    VIDEO_FILTER_MAP,
    VIDEO_SOUND_LABELS,
    apply_bassboost_style,
    format_fade_sec,
    get_bassboost_config,
    get_underwater_config,
    is_valid_video_stretch,
    parse_bassboost_freq,
    parse_bassboost_input,
    parse_combined_fade_input,
    parse_single_fade_input,
    parse_video_stretch,
    underwater_segment_duration,
    validate_single_fade,
)
from ..media.probe import (
    extract_audio_tags_and_cover,
    parse_time_interval,
    probe_media,
)
from ..media.processor import effective_visual_duration, estimate_effective_duration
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
from ..ui.progress import LiveProgressReporter
from .app import BotApp

log = logging.getLogger(__name__)

AUDIO_MIME_PREFIXES = ("audio/",)
VIDEO_MIME_PREFIXES = ("video/",)
AUDIO_EXTS = {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".wma"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".3gp"}


def _iter_rich_blocks(blocks: Any):
    """Depth-first walk of incoming Bot API 10.5 RichMessage blocks (including nested containers)."""
    if not isinstance(blocks, list):
        return
    for block in blocks:
        if not isinstance(block, dict):
            continue
        yield block
        nested = block.get("blocks")
        if isinstance(nested, list):
            yield from _iter_rich_blocks(nested)
        items = block.get("items")
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict) and isinstance(item.get("blocks"), list):
                    yield from _iter_rich_blocks(item["blocks"])


def _classify_document(doc: dict[str, Any]) -> tuple[str, dict[str, Any], str] | None:
    mime = (doc.get("mime_type") or "").lower()
    fname = doc.get("file_name") or ""
    ext = Path(fname).suffix.lower()
    if mime.startswith(AUDIO_MIME_PREFIXES) or ext in AUDIO_EXTS:
        return "audio", doc, ext or ".mp3"
    if mime.startswith(VIDEO_MIME_PREFIXES) or ext in VIDEO_EXTS:
        return "video", doc, ext or ".mp4"
    return None


def _detect_media_payload(msg: dict[str, Any]) -> tuple[str, dict[str, Any], str] | None:
    """
    Return `(kind, tg_obj, default_ext)` if message contains editable media
    (either standard top-level fields or embedded inside Bot API 10.5 `rich_message.blocks`):
      - kind in {"audio", "voice", "video", "video_note"}
    """
    if "audio" in msg:
        obj = msg["audio"]
        ext = Path(obj.get("file_name") or "audio.mp3").suffix or ".mp3"
        return "audio", obj, ext.lower()
    if "voice" in msg:
        return "voice", msg["voice"], ".ogg"
    if "video_note" in msg:
        return "video_note", msg["video_note"], ".mp4"
    if "video" in msg:
        obj = msg["video"]
        ext = Path(obj.get("file_name") or "video.mp4").suffix or ".mp4"
        return "video", obj, ext.lower()
    if "animation" in msg:
        obj = msg["animation"]
        ext = Path(obj.get("file_name") or "anim.mp4").suffix or ".mp4"
        return "video", obj, ext.lower()
    if "document" in msg:
        return _classify_document(msg["document"])

    rm = msg.get("rich_message")
    if isinstance(rm, dict):
        for block in _iter_rich_blocks(rm.get("blocks")):
            btype = block.get("type")
            if btype == "audio" and isinstance(block.get("audio"), dict):
                obj = block["audio"]
                ext = Path(obj.get("file_name") or "audio.mp3").suffix or ".mp3"
                return "audio", obj, ext.lower()
            if btype == "voice_note" and isinstance(block.get("voice_note"), dict):
                return "voice", block["voice_note"], ".ogg"
            if btype == "video_note" and isinstance(block.get("video_note"), dict):
                return "video_note", block["video_note"], ".mp4"
            if btype == "video" and isinstance(block.get("video"), dict):
                obj = block["video"]
                ext = Path(obj.get("file_name") or "video.mp4").suffix or ".mp4"
                return "video", obj, ext.lower()
            if btype == "animation" and isinstance(block.get("animation"), dict):
                obj = block["animation"]
                ext = Path(obj.get("file_name") or "anim.mp4").suffix or ".mp4"
                return "video", obj, ext.lower()
            if btype == "document" and isinstance(block.get("document"), dict):
                found = _classify_document(block["document"])
                if found:
                    return found
    return None


def _extract_photo_file_id(msg: dict[str, Any]) -> str | None:
    """Extract photo/image file_id from standard message fields or embedded `rich_message.blocks`."""
    photos = msg.get("photo")
    if isinstance(photos, list) and photos:
        return photos[-1].get("file_id")
    doc = msg.get("document")
    if isinstance(doc, dict) and (doc.get("mime_type") or "").startswith("image/"):
        return doc.get("file_id")
    rm = msg.get("rich_message")
    if isinstance(rm, dict):
        for block in _iter_rich_blocks(rm.get("blocks")):
            btype = block.get("type")
            if btype == "photo" and isinstance(block.get("photo"), list) and block["photo"]:
                fid = block["photo"][-1].get("file_id")
                if fid:
                    return fid
            if btype == "document" and isinstance(block.get("document"), dict):
                bdoc = block["document"]
                if (bdoc.get("mime_type") or "").startswith("image/") and bdoc.get("file_id"):
                    return bdoc["file_id"]
    return None


def _normalize_cover_image(src: Path, dest_jpg: Path) -> Path:
    im = Image.open(src).convert("RGB")
    im.thumbnail((1000, 1000), Image.Resampling.LANCZOS)
    dest_jpg.parent.mkdir(parents=True, exist_ok=True)
    im.save(dest_jpg, format="JPEG", quality=90)
    return dest_jpg


async def handle_update(app: BotApp, update: dict[str, Any]) -> None:
    try:
        if "callback_query" in update:
            await _handle_callback(app, update["callback_query"])
        elif "message" in update:
            await _handle_message(app, update["message"])
    except Exception:
        log.exception("Unhandled error processing update %s", update.get("update_id"))


# ── Message Handling ──────────────────────────────────────────────────────────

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
            settings = await app.db.get_user_settings(user_id)
            await app.api.send_rich_message(chat_id, build_settings_menu(settings))
            return
        if cmd == "/files":
            recs, total = await app.db.list_user_files(user_id, offset=0, limit=8)
            await app.api.send_rich_message(chat_id, build_my_files_menu(recs, total, 0))
            return

    # 2. Check pending menu input (default settings: artist / title / cover)
    menu_action, menu_chat_id, menu_msg_id = await app.db.get_menu_pending(user_id)
    if menu_action:
        handled = await _handle_menu_pending_input(app, msg, user_id, chat_id, menu_action, menu_chat_id, menu_msg_id)
        if handled:
            return

    # 3. Check pending editor input (trim / bassboost / artist / title / cover / replace_audio)
    pending_sess = await app.db.get_pending_session(user_id)
    if pending_sess:
        handled = await _handle_session_pending_input(app, msg, pending_sess)
        if handled:
            return

    # 4. New incoming media upload (audio, voice, video, video_note, audio/video document)
    detected = _detect_media_payload(msg)
    if detected:
        await _handle_media_upload(app, msg, user_id, chat_id, detected)
        return

    # 5. Friendly hint on plain text when nothing is pending
    if text:
        await app.api.send_rich_message(chat_id, build_start_menu())


async def _handle_menu_pending_input(
    app: BotApp,
    msg: dict[str, Any],
    user_id: int,
    chat_id: int,
    action: str,
    menu_chat_id: int | None,
    menu_msg_id: int | None,
) -> bool:
    # If user sends a new audio/video while editing text settings, let media upload handle it
    if _detect_media_payload(msg):
        await app.db.set_menu_pending(user_id, None)
        return False

    if action in ("set_art", "set_tit"):
        text = (msg.get("text") or "").strip()
        if not text:
            await app.api.send_message(chat_id, "Пришлите текст или нажмите «⬅️ Назад».")
            return True
        if action == "set_art":
            settings = await app.db.update_user_settings(user_id, default_artist=text[:120])
        else:
            settings = await app.db.update_user_settings(user_id, default_title=text[:120])
        await app.db.set_menu_pending(user_id, None)
        await app.api.delete_message(chat_id, int(msg["message_id"]))
        if menu_chat_id and menu_msg_id:
            await app.api.edit_rich_message(menu_chat_id, menu_msg_id, build_settings_menu(settings))
        else:
            await app.api.send_rich_message(chat_id, build_settings_menu(settings))
        return True

    if action == "set_cov":
        file_id = _extract_photo_file_id(msg)
        if not file_id:
            await app.api.send_message(chat_id, "Пришлите картинку (фото) или нажмите «⬅️ Назад».")
            return True

        raw_dl = app.config.tmp_dir / f"defcov_{user_id}_{uuid.uuid4().hex[:6]}"
        dest_jpg = app.config.files_dir / str(user_id) / "default_cover.jpg"
        try:
            await app.api.download_file(file_id, raw_dl)
            _normalize_cover_image(raw_dl, dest_jpg)
        finally:
            raw_dl.unlink(missing_ok=True)

        settings = await app.db.update_user_settings(
            user_id,
            default_cover_path=str(dest_jpg),
            default_cover_file_id=None,
        )
        await app.db.set_menu_pending(user_id, None)
        await app.api.delete_message(chat_id, int(msg["message_id"]))
        if menu_chat_id and menu_msg_id:
            await app.api.edit_rich_message(menu_chat_id, menu_msg_id, build_settings_menu(settings))
        else:
            await app.api.send_rich_message(chat_id, build_settings_menu(settings))
        return True

    return False


async def _handle_session_pending_input(
    app: BotApp,
    msg: dict[str, Any],
    sess: EditorSession,
) -> bool:
    pending = sess.pending_input
    chat_id = int(msg["chat"]["id"])
    rec = await app.db.get_media_file(sess.file_id)
    if not rec:
        sess.pending_input = None
        await app.db.save_session(sess)
        return False

    # Waiting for replacement audio in Video Editor
    if pending == "replace_audio":
        detected = _detect_media_payload(msg)
        if detected and detected[0] in ("audio", "voice"):
            _, obj, ext = detected
            size = int(obj.get("file_size") or 0)
            if size > app.config.max_download_mb * 1024 * 1024:
                await app.api.send_message(
                    chat_id, f"❌ Файл слишком большой (максимум {app.config.max_download_mb} МБ)."
                )
                return True
            dest = app.config.files_dir / str(sess.user_id) / f"repaud_{sess.sid}_{uuid.uuid4().hex[:6]}{ext}"
            await app.api.download_file(obj["file_id"], dest)
            sess.state["sound_mode"] = "replace"
            sess.state["replace_audio_path"] = str(dest)
            sess.view = "main"
            sess.pending_input = None
            await app.api.delete_message(chat_id, int(msg["message_id"]))
            await app.render_video_session(sess, rec)
            return True
        if detected:
            # User sent a new video instead -> drop pending and process new video
            sess.pending_input = None
            await app.db.save_session(sess)
            return False
        await app.api.send_message(chat_id, "Отправьте аудиофайл или голосовое, либо нажмите «⬅️ Назад».")
        return True

    # Waiting for cover photo in Audio Editor
    if pending == "cover":
        file_id = _extract_photo_file_id(msg)
        if file_id:
            raw_dl = app.config.tmp_dir / f"cov_{sess.sid}_{uuid.uuid4().hex[:6]}"
            dest_jpg = app.config.files_dir / str(sess.user_id) / f"cover_{sess.sid}_{uuid.uuid4().hex[:6]}.jpg"
            try:
                await app.api.download_file(file_id, raw_dl)
                _normalize_cover_image(raw_dl, dest_jpg)
            finally:
                raw_dl.unlink(missing_ok=True)
            sess.state["cover_path"] = str(dest_jpg)
            sess.preview_file_id = None
            sess.preview_sig = None
            sess.view = "main"
            sess.pending_input = None
            await app.api.delete_message(chat_id, int(msg["message_id"]))
            await app.render_audio_session(sess, rec)
            return True
        if _detect_media_payload(msg):
            sess.pending_input = None
            await app.db.save_session(sess)
            return False
        await app.api.send_message(chat_id, "Пришлите картинку (фото) для обложки или нажмите «⬅️ Назад».")
        return True

    # Any other pending input expects text -> if user sends new media, start fresh editor
    if _detect_media_payload(msg):
        sess.pending_input = None
        await app.db.save_session(sess)
        return False

    text = (msg.get("text") or "").strip()
    if not text:
        return False

    if pending == "trim":
        try:
            start, end = parse_time_interval(text, rec.duration)
        except ValueError as exc:
            await app.api.send_message(chat_id, f"⚠️ {exc}")
            return True
        sess.state["trim_start"] = start
        sess.state["trim_end"] = end
        sess.view = "main"
        sess.pending_input = None
        await app.api.delete_message(chat_id, int(msg["message_id"]))
        if sess.editor_type == "video":
            await app.render_video_session(sess, rec)
        else:
            await app.render_audio_session(sess, rec)
        return True

    if pending == "bassboost":
        try:
            lvl, hz = parse_bassboost_input(text)
        except ValueError as exc:
            await app.api.send_message(chat_id, f"⚠️ {exc}")
            return True
        if lvl is not None:
            sess.state["bassboost"] = lvl
        if hz is not None:
            sess.state["bb_freq"] = hz
            if lvl is None and int(sess.state.get("bassboost") or 0) <= 0:
                sess.state["bassboost"] = 300
        sess.view = "bassboost"
        sess.pending_input = "bassboost"
        await app.api.delete_message(chat_id, int(msg["message_id"]))
        if sess.editor_type == "video":
            await app.render_video_session(sess, rec)
        else:
            await app.render_audio_session(sess, rec)
        return True

    if pending == "bb_freq":
        try:
            hz = parse_bassboost_freq(text)
        except ValueError as exc:
            await app.api.send_message(chat_id, f"⚠️ {exc}")
            return True
        sess.state["bb_freq"] = hz
        if int(sess.state.get("bassboost") or 0) <= 0:
            sess.state["bassboost"] = 300
        sess.view = "bassboost"
        sess.pending_input = "bassboost"
        await app.api.delete_message(chat_id, int(msg["message_id"]))
        if sess.editor_type == "video":
            await app.render_video_session(sess, rec)
        else:
            await app.render_audio_session(sess, rec)
        return True

    if pending == "stretch":
        try:
            stretch_val = parse_video_stretch(text)
        except ValueError as exc:
            await app.api.send_message(chat_id, f"⚠️ {exc}")
            return True
        sess.state["video_stretch"] = stretch_val
        sess.view = "main"
        sess.pending_input = None
        await app.api.delete_message(chat_id, int(msg["message_id"]))
        await app.render_video_session(sess, rec)
        return True

    if pending == "fade":
        eff_dur = effective_visual_duration(rec.duration, sess.state, app.outros)
        try:
            new_in, new_out = parse_combined_fade_input(
                text,
                float(sess.state.get("fade_in") or 0.0),
                float(sess.state.get("fade_out") or 0.0),
                eff_dur,
            )
        except ValueError as exc:
            await app.api.send_message(chat_id, f"⚠️ {exc}")
            return True
        sess.state["fade_in"] = new_in
        sess.state["fade_out"] = new_out
        sess.view = "fade"
        sess.pending_input = "fade"
        await app.api.delete_message(chat_id, int(msg["message_id"]))
        await app.render_video_session(sess, rec)
        return True

    if pending in ("fade_in", "fade_out"):
        side = "in" if pending == "fade_in" else "out"
        other = float(sess.state.get("fade_out" if side == "in" else "fade_in") or 0.0)
        eff_dur = effective_visual_duration(rec.duration, sess.state, app.outros)
        try:
            val = parse_single_fade_input(text, side, other, eff_dur)
        except ValueError as exc:
            await app.api.send_message(chat_id, f"⚠️ {exc}")
            return True
        sess.state["fade_in" if side == "in" else "fade_out"] = val
        sess.view = "fade"
        sess.pending_input = "fade"
        await app.api.delete_message(chat_id, int(msg["message_id"]))
        await app.render_video_session(sess, rec)
        return True

    if pending == "uw_range":
        total_dur = _effective_duration_for_session(sess, rec, app)
        if text.strip().lower() in ("весь", "сброс", "reset", "all", "0"):
            sess.state["uw_start"] = None
            sess.state["uw_end"] = None
        else:
            try:
                start, end = parse_time_interval(text, total_dur)
            except ValueError as exc:
                await app.api.send_message(chat_id, f"⚠️ {exc}")
                return True
            sess.state["uw_start"] = start
            sess.state["uw_end"] = end
            if str(sess.state.get("underwater") or "none") == "none":
                sess.state["underwater"] = "classic"
        sess.view = "underwater"
        sess.pending_input = "underwater"
        await app.api.delete_message(chat_id, int(msg["message_id"]))
        await _render_session(app, sess, rec)
        return True

    if pending == "underwater":
        cfg = get_underwater_config(sess.state)
        seg_dur = underwater_segment_duration(cfg, _effective_duration_for_session(sess, rec, app))
        try:
            new_in, new_out = parse_combined_fade_input(text, cfg.fade_in, cfg.fade_out, seg_dur)
        except ValueError as exc:
            await app.api.send_message(chat_id, f"⚠️ {exc}")
            return True
        sess.state["uw_fade_in"] = new_in
        sess.state["uw_fade_out"] = new_out
        if (new_in > 0 or new_out > 0) and cfg.mode == "none":
            sess.state["underwater"] = "classic"
        sess.view = "underwater"
        sess.pending_input = "underwater"
        await app.api.delete_message(chat_id, int(msg["message_id"]))
        await _render_session(app, sess, rec)
        return True

    if pending in ("uw_fin", "uw_fout"):
        side = "in" if pending == "uw_fin" else "out"
        cfg = get_underwater_config(sess.state)
        seg_dur = underwater_segment_duration(cfg, _effective_duration_for_session(sess, rec, app))
        other = cfg.fade_out if side == "in" else cfg.fade_in
        try:
            val = parse_single_fade_input(text, side, other, seg_dur)
        except ValueError as exc:
            await app.api.send_message(chat_id, f"⚠️ {exc}")
            return True
        sess.state["uw_fade_in" if side == "in" else "uw_fade_out"] = val
        if val > 0 and cfg.mode == "none":
            sess.state["underwater"] = "classic"
        sess.view = "underwater"
        sess.pending_input = "underwater"
        await app.api.delete_message(chat_id, int(msg["message_id"]))
        await _render_session(app, sess, rec)
        return True

    if pending in ("artist", "title"):
        sess.state[pending] = text[:120]
        sess.view = "main"
        sess.pending_input = None
        await app.api.delete_message(chat_id, int(msg["message_id"]))
        await app.render_audio_session(sess, rec)
        return True

    return False


async def _handle_media_upload(
    app: BotApp,
    msg: dict[str, Any],
    user_id: int,
    chat_id: int,
    detected: tuple[str, dict[str, Any], str],
) -> None:
    kind, obj, ext = detected
    file_size = int(obj.get("file_size") or 0)
    max_bytes = app.config.max_download_mb * 1024 * 1024
    if file_size > max_bytes:
        await app.api.send_message(
            chat_id,
            f"❌ Файл слишком большой ({file_size / (1024 * 1024):.1f} МБ). "
            f"Максимум для Bot API: {app.config.max_download_mb} МБ.",
        )
        return

    kind_titles = {
        "video": "Загрузка видео",
        "video_note": "Загрузка кружка",
        "audio": "Загрузка аудио",
        "voice": "Загрузка голосового",
    }
    reporter = LiveProgressReporter(
        app.api,
        chat_id,
        kind_titles.get(kind, "Загрузка файла"),
        chat_action="typing",
    )
    await reporter.start("📥 Скачивание из Telegram", percent=5.0, total_bytes=file_size or None)
    uid = uuid.uuid4().hex[:10]
    user_dir = app.config.files_dir / str(user_id)
    local_path = user_dir / f"{uid}{ext}"

    async def _on_dl_progress(done_bytes: int, total_bytes: int | None) -> None:
        tot = total_bytes or file_size or None
        pct = min(65.0, (done_bytes / tot) * 65.0) if tot and tot > 0 else 35.0
        await reporter.update(
            stage="📥 Скачивание из Telegram",
            percent=pct,
            size_bytes=done_bytes,
            total_bytes=tot,
        )

    try:
        await app.api.download_file(obj["file_id"], local_path, on_progress=_on_dl_progress)
        await reporter.update(
            stage="🔍 Анализ медиа (ffprobe)",
            percent=72.0,
            size_bytes=local_path.stat().st_size if local_path.exists() else file_size or None,
            force=True,
        )
        pr = await probe_media(local_path)

        artist = pr.artist or obj.get("performer")
        title = pr.title or obj.get("title")
        cover_path: Path | None = None

        if kind == "audio":
            tag_art, tag_tit, extracted_cover = extract_audio_tags_and_cover(
                local_path, user_dir / f"{uid}_cover.jpg"
            )
            artist = tag_art or artist
            title = tag_tit or title
            cover_path = extracted_cover

            # Fallback to Telegram audio thumbnail if file has no embedded APIC
            if cover_path is None:
                thumb = obj.get("thumbnail") or obj.get("thumb")
                if isinstance(thumb, dict) and thumb.get("file_id"):
                    raw_th = app.config.tmp_dir / f"th_{uid}"
                    try:
                        await app.api.download_file(thumb["file_id"], raw_th)
                        cover_path = _normalize_cover_image(raw_th, user_dir / f"{uid}_cover.jpg")
                    except Exception:
                        cover_path = None
                    finally:
                        raw_th.unlink(missing_ok=True)

        orig_name = obj.get("file_name") or (
            title if title else (
                f"circle_{uid}" if kind == "video_note" else f"{kind}_{uid}"
            )
        )
        rec = await app.db.add_media_file(
            user_id=user_id,
            kind=kind,
            local_path=str(local_path),
            original_name=orig_name,
            tg_file_id=obj["file_id"],
            duration=pr.duration or float(obj.get("duration") or 0),
            size_bytes=pr.size_bytes or file_size,
            width=pr.width or int(obj.get("width") or obj.get("length") or 0),
            height=pr.height or int(obj.get("height") or obj.get("length") or 0),
            fps=pr.fps,
            bitrate_kbps=pr.bitrate_kbps,
            codec=pr.codec,
            artist=artist,
            title=title,
            cover_path=str(cover_path) if cover_path else None,
            has_audio=pr.has_audio,
            max_per_user=app.config.max_files_per_user,
        )
        await reporter.update(
            stage="🖼 Подготовка редактора и превью",
            percent=90.0,
            size_bytes=pr.size_bytes or file_size or None,
            resolution=f"{pr.width} × {pr.height}" if pr.width and pr.height else None,
            force=True,
        )
        await app.open_editor_for_record(user_id=user_id, chat_id=chat_id, rec=rec)
    except Exception as exc:
        log.exception("Failed handling media upload from user %s", user_id)
        local_path.unlink(missing_ok=True)
        await app.api.send_message(chat_id, f"❌ Не удалось открыть файл: {exc}")
    finally:
        await reporter.close()


# ── Callback Query Routing ────────────────────────────────────────────────────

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
        await _handle_menu_callback(app, cb_id, data, user_id, chat_id, message_id)
        return

    if data.startswith("v:"):
        await _handle_video_callback(app, cb_id, data, user_id, chat_id, message_id)
        return

    if data.startswith("a:"):
        await _handle_audio_callback(app, cb_id, data, user_id, chat_id, message_id)
        return

    await app.api.answer_callback_query(cb_id)


async def _handle_menu_callback(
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
        settings = await app.db.get_user_settings(user_id)
        await app.api.answer_callback_query(cb_id)

        if sub == "":
            await app.db.set_menu_pending(user_id, None)
            await app.api.edit_rich_message(chat_id, message_id, build_settings_menu(settings))
            return

        if sub in ("art", "tit"):
            await app.db.set_menu_pending(user_id, f"set_{sub}", chat_id, message_id)
            await app.api.edit_rich_message(chat_id, message_id, build_settings_prompt(sub, settings))
            return

        if sub == "cov":
            await app.db.set_menu_pending(user_id, "set_cov", chat_id, message_id)
            files = None
            cover_media = None
            if settings.default_cover_file_id:
                cover_media = settings.default_cover_file_id
            elif settings.default_cover_path and Path(settings.default_cover_path).exists():
                cover_media = "attach://cover"
                files = {"cover": UploadFile(Path(settings.default_cover_path), "cover.jpg", "image/jpeg")}
            edited = await app.api.edit_rich_message(
                chat_id,
                message_id,
                build_settings_prompt("cov", settings, cover_media=cover_media),
                files=files,
            )
            if files and edited:
                fid = extract_first_photo_file_id(edited)
                if fid:
                    await app.db.update_user_settings(user_id, default_cover_file_id=fid)
            return

        if sub == "clr_art":
            settings = await app.db.update_user_settings(user_id, default_artist=None)
            await app.db.set_menu_pending(user_id, None)
            await app.api.edit_rich_message(chat_id, message_id, build_settings_menu(settings))
            return

        if sub == "clr_tit":
            settings = await app.db.update_user_settings(user_id, default_title=None)
            await app.db.set_menu_pending(user_id, None)
            await app.api.edit_rich_message(chat_id, message_id, build_settings_menu(settings))
            return

        if sub == "clr_cov":
            if settings.default_cover_path:
                Path(settings.default_cover_path).unlink(missing_ok=True)
            settings = await app.db.update_user_settings(
                user_id, default_cover_path=None, default_cover_file_id=None
            )
            await app.db.set_menu_pending(user_id, None)
            await app.api.edit_rich_message(chat_id, message_id, build_settings_menu(settings))
            return

    if action == "files":
        page = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
        await app.db.set_menu_pending(user_id, None)
        await app.api.answer_callback_query(cb_id)
        recs, total = await app.db.list_user_files(user_id, offset=page * 8, limit=8)
        await app.api.edit_rich_message(chat_id, message_id, build_my_files_menu(recs, total, page))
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


def _apply_bassboost_callback(sess: EditorSession, parts: list[str]) -> None:
    """Shared Bassboost Studio callback handler for both Video and Audio editors."""
    if len(parts) < 4:
        return
    sub = parts[3]
    if sub == "off":
        sess.state["bassboost"] = 0
    elif sub == "st" and len(parts) >= 5:
        apply_bassboost_style(sess.state, parts[4])
    elif sub == "lv" and len(parts) >= 5 and parts[4].isdigit():
        val = int(parts[4])
        sess.state["bassboost"] = 0 if val <= 0 else max(100, min(1000, val))
    elif sub == "drv":
        cfg = get_bassboost_config(sess.state)
        nxt = BASSBOOST_DRIVE_ORDER[(BASSBOOST_DRIVE_ORDER.index(cfg.drive) + 1) % len(BASSBOOST_DRIVE_ORDER)]
        sess.state["bb_drive"] = nxt
        if cfg.level <= 0:
            sess.state["bassboost"] = 300
    elif sub == "wid":
        cfg = get_bassboost_config(sess.state)
        nxt = BASSBOOST_WIDTH_ORDER[(BASSBOOST_WIDTH_ORDER.index(cfg.width) + 1) % len(BASSBOOST_WIDTH_ORDER)]
        sess.state["bb_width"] = nxt
        if cfg.level <= 0:
            sess.state["bassboost"] = 300
    elif sub == "lim":
        cfg = get_bassboost_config(sess.state)
        sess.state["bb_limiter"] = not cfg.limiter
        if cfg.level <= 0:
            sess.state["bassboost"] = 300
    elif sub == "cut":
        cfg = get_bassboost_config(sess.state)
        sess.state["bb_cut_highs"] = not cfg.cut_highs
        if cfg.level <= 0:
            sess.state["bassboost"] = 300
    elif sub == "frq" and len(parts) >= 5 and parts[4].isdigit():
        sess.state["bb_freq"] = max(30, min(250, int(parts[4])))
        if int(sess.state.get("bassboost") or 0) <= 0:
            sess.state["bassboost"] = 300
    elif sub.isdigit():
        val = int(sub)
        sess.state["bassboost"] = 0 if val <= 0 else max(100, min(1000, val))
    sess.view = "bassboost"
    sess.pending_input = "bassboost"


def _effective_duration_for_session(sess: EditorSession, rec: Any, app: BotApp) -> float:
    if sess.editor_type == "video":
        return effective_visual_duration(rec.duration, sess.state, app.outros)
    return max(0.5, estimate_effective_duration(rec.duration, sess.state, is_audio=True))


async def _render_session(app: BotApp, sess: EditorSession, rec: Any) -> None:
    if sess.editor_type == "video":
        await app.render_video_session(sess, rec)
    else:
        await app.render_audio_session(sess, rec)


async def _handle_underwater_callback(
    app: BotApp,
    cb_id: str,
    sess: EditorSession,
    rec: Any,
    parts: list[str],
) -> None:
    """Shared Underwater Studio callback handler for both Video and Audio editors."""
    if len(parts) < 4:
        await app.api.answer_callback_query(cb_id)
        return
    total_dur = _effective_duration_for_session(sess, rec, app)
    cfg = get_underwater_config(sess.state)
    seg_dur = underwater_segment_duration(cfg, total_dur)
    sub = parts[3]

    if sub == "m" and len(parts) >= 5:
        if parts[4] in UNDERWATER_MAP:
            sess.state["underwater"] = parts[4]
    elif sub in UNDERWATER_MAP:
        sess.state["underwater"] = sub
    elif sub == "r" and len(parts) >= 5:
        preset = parts[4]
        if preset == "f5":
            sess.state["uw_start"], sess.state["uw_end"] = 0.0, min(5.0, round(total_dur, 2))
        elif preset == "f10":
            sess.state["uw_start"], sess.state["uw_end"] = 0.0, min(10.0, round(total_dur, 2))
        elif preset == "f15":
            sess.state["uw_start"], sess.state["uw_end"] = 0.0, min(15.0, round(total_dur, 2))
        elif preset == "a5":
            if total_dur <= 5.5:
                await app.api.answer_callback_query(
                    cb_id,
                    f"Ролик слишком короткий ({format_fade_sec(total_dur)}). Пришлите интервал вручную, например: 2-",
                    show_alert=True,
                )
                return
            sess.state["uw_start"], sess.state["uw_end"] = 5.0, round(total_dur, 2)
        elif preset == "l10":
            sess.state["uw_start"], sess.state["uw_end"] = max(0.0, round(total_dur - 10.0, 2)), round(total_dur, 2)
        elif preset == "reset":
            sess.state["uw_start"], sess.state["uw_end"] = None, None
        if preset != "reset" and cfg.mode == "none":
            sess.state["underwater"] = "classic"
    elif sub == "foff":
        sess.state["uw_fade_in"] = 0.0
        sess.state["uw_fade_out"] = 0.0
    elif sub == "both":
        val = min(DEFAULT_FADE_SEC, max(0.2, round(seg_dur / 2.0, 1)))
        sess.state["uw_fade_in"] = val
        sess.state["uw_fade_out"] = val
        if cfg.mode == "none":
            sess.state["underwater"] = "classic"
    elif sub == "tin":
        if cfg.fade_in > 0:
            sess.state["uw_fade_in"] = 0.0
        else:
            avail = max(0.0, round(seg_dur - cfg.fade_out, 1))
            if avail < 0.2:
                half = format_fade_sec(round(seg_dur / 2.0, 1))
                await app.api.answer_callback_query(
                    cb_id,
                    f"Нет места: выход уже {format_fade_sec(cfg.fade_out)} из {format_fade_sec(seg_dur)}. "
                    f"Уменьшите выход (например до {half}).",
                    show_alert=True,
                )
                return
            sess.state["uw_fade_in"] = min(DEFAULT_FADE_SEC, avail)
            if cfg.mode == "none":
                sess.state["underwater"] = "classic"
    elif sub == "tout":
        if cfg.fade_out > 0:
            sess.state["uw_fade_out"] = 0.0
        else:
            avail = max(0.0, round(seg_dur - cfg.fade_in, 1))
            if avail < 0.2:
                half = format_fade_sec(round(seg_dur / 2.0, 1))
                await app.api.answer_callback_query(
                    cb_id,
                    f"Нет места: погружение уже {format_fade_sec(cfg.fade_in)} из {format_fade_sec(seg_dur)}. "
                    f"Уменьшите погружение (например до {half}).",
                    show_alert=True,
                )
                return
            sess.state["uw_fade_out"] = min(DEFAULT_FADE_SEC, avail)
            if cfg.mode == "none":
                sess.state["underwater"] = "classic"
    elif sub == "s" and len(parts) >= 6 and parts[4] in ("in", "out"):
        side = parts[4]
        other = cfg.fade_out if side == "in" else cfg.fade_in
        try:
            validated = validate_single_fade(side, float(parts[5]), other, seg_dur)
        except ValueError as exc:
            await app.api.answer_callback_query(cb_id, str(exc)[:195], show_alert=True)
            return
        sess.state["uw_fade_in" if side == "in" else "uw_fade_out"] = validated
        if validated > 0 and cfg.mode == "none":
            sess.state["underwater"] = "classic"

    sess.view = "underwater"
    sess.pending_input = "underwater"
    await app.api.answer_callback_query(cb_id)
    await _render_session(app, sess, rec)


# ── Video Editor Callbacks ────────────────────────────────────────────────────

async def _handle_video_callback(
    app: BotApp,
    cb_id: str,
    data: str,
    user_id: int,
    chat_id: int,
    message_id: int,
) -> None:
    parts = data.split(":")
    if len(parts) < 3:
        await app.api.answer_callback_query(cb_id)
        return
    sid = parts[1]
    cmd = parts[2]

    async with app.lock_for(f"s:{sid}"):
        sess = await app.db.get_session(sid)
        if not sess or sess.user_id != user_id:
            await app.api.answer_callback_query(cb_id, "Сессия устарела — отправьте файл заново.", show_alert=True)
            return

        if cmd == "close":
            await app.api.answer_callback_query(cb_id)
            await app.db.delete_session(sid)
            await app.api.delete_message(chat_id, message_id)
            return

        rec = await app.db.get_media_file(sess.file_id)
        if not rec or not Path(rec.local_path).exists():
            await app.api.answer_callback_query(cb_id, "Исходный файл был удалён.", show_alert=True)
            return

        if cmd == "go":
            if app.is_rendering(sid):
                await app.api.answer_callback_query(cb_id, "⏳ Уже идёт обработка...")
                return
            await app.api.answer_callback_query(cb_id, "⏳ Запускаю обработку...")
            await app.run_video_export(sess, rec, preview_only=False)
            return

        if cmd == "prev":
            if app.is_rendering(sid):
                await app.api.answer_callback_query(cb_id, "⏳ Подождите окончания обработки...")
                return
            await app.api.answer_callback_query(cb_id, "👁 Генерирую превью...")
            await app.run_video_export(sess, rec, preview_only=True)
            return

        if cmd == "uw" and len(parts) >= 4:
            await _handle_underwater_callback(app, cb_id, sess, rec, parts)
            return

        if cmd == "fade" and len(parts) >= 4:
            eff_dur = effective_visual_duration(rec.duration, sess.state, app.outros)
            fi = float(sess.state.get("fade_in") or 0.0)
            fo = float(sess.state.get("fade_out") or 0.0)
            sub = parts[3]
            if sub == "off":
                sess.state["fade_in"] = 0.0
                sess.state["fade_out"] = 0.0
            elif sub == "aud":
                sess.state["fade_audio"] = not bool(sess.state.get("fade_audio", True))
            elif sub == "both":
                val = min(DEFAULT_FADE_SEC, max(0.2, round(eff_dur / 2.0, 1)))
                sess.state["fade_in"] = val
                sess.state["fade_out"] = val
            elif sub == "tin":
                if fi > 0:
                    sess.state["fade_in"] = 0.0
                else:
                    avail = max(0.0, round(eff_dur - fo, 1))
                    if avail < 0.2:
                        half = format_fade_sec(round(eff_dur / 2.0, 1))
                        await app.api.answer_callback_query(
                            cb_id,
                            f"Нет места: растворение уже {format_fade_sec(fo)} из {format_fade_sec(eff_dur)}. "
                            f"Уменьшите растворение (например до {half}).",
                            show_alert=True,
                        )
                        return
                    sess.state["fade_in"] = min(DEFAULT_FADE_SEC, avail)
            elif sub == "tout":
                if fo > 0:
                    sess.state["fade_out"] = 0.0
                else:
                    avail = max(0.0, round(eff_dur - fi, 1))
                    if avail < 0.2:
                        half = format_fade_sec(round(eff_dur / 2.0, 1))
                        await app.api.answer_callback_query(
                            cb_id,
                            f"Нет места: появление уже {format_fade_sec(fi)} из {format_fade_sec(eff_dur)}. "
                            f"Уменьшите появление (например до {half}).",
                            show_alert=True,
                        )
                        return
                    sess.state["fade_out"] = min(DEFAULT_FADE_SEC, avail)
            elif sub == "s" and len(parts) >= 6 and parts[4] in ("in", "out"):
                side = parts[4]
                other = fo if side == "in" else fi
                try:
                    req = float(parts[5])
                    validated = validate_single_fade(side, req, other, eff_dur)
                except ValueError as exc:
                    await app.api.answer_callback_query(cb_id, str(exc)[:195], show_alert=True)
                    return
                sess.state["fade_in" if side == "in" else "fade_out"] = validated
            sess.view = "fade"
            sess.pending_input = "fade"
            await app.api.answer_callback_query(cb_id)
            await app.render_video_session(sess, rec)
            return

        await app.api.answer_callback_query(cb_id)

        if cmd == "back":
            sess.view = "main"
            sess.pending_input = None

        elif cmd == "fmt" and len(parts) >= 4:
            new_fmt = parts[3]
            if new_fmt in ("circle", "video", "gif", "voice", "mp3"):
                sess.state["format"] = new_fmt

        elif cmd == "rot":
            sess.state["rotation"] = (int(sess.state.get("rotation", 0)) + 90) % 360

        elif cmd == "mir":
            sess.state["mirror"] = not bool(sess.state.get("mirror", False))

        elif cmd == "spoil":
            sess.state["has_spoiler"] = not bool(sess.state.get("has_spoiler", False))

        elif cmd == "cfit" and len(parts) >= 4:
            if parts[3] in CIRCLE_FIT_LABELS:
                sess.state["circle_fit"] = parts[3]

        elif cmd == "view" and len(parts) >= 4:
            target = ":".join(parts[3:])
            sess.view = target
            if target == "trim":
                sess.pending_input = "trim"
            elif target == "bassboost":
                sess.pending_input = "bassboost"
            elif target == "bb_freq":
                sess.pending_input = "bb_freq"
            elif target == "stretch":
                sess.pending_input = "stretch"
            elif target in ("fade", "fade_in", "fade_out", "underwater", "uw_range", "uw_fin", "uw_fout"):
                sess.pending_input = target
            else:
                sess.pending_input = None

        elif cmd == "trim" and len(parts) >= 4:
            preset = parts[3]
            dur = max(1.0, rec.duration)
            if preset == "f15":
                sess.state["trim_start"], sess.state["trim_end"] = 0.0, min(15.0, dur)
            elif preset == "f30":
                sess.state["trim_start"], sess.state["trim_end"] = 0.0, min(30.0, dur)
            elif preset == "l15":
                sess.state["trim_start"], sess.state["trim_end"] = max(0.0, dur - 15.0), dur
            elif preset == "l30":
                sess.state["trim_start"], sess.state["trim_end"] = max(0.0, dur - 30.0), dur
            elif preset == "reset":
                sess.state["trim_start"], sess.state["trim_end"] = None, None
            sess.view = "main"
            sess.pending_input = None

        elif cmd == "spd" and len(parts) >= 4:
            try:
                val = float(parts[3])
                if 0.5 <= val <= 2.0:
                    sess.state["speed"] = val
            except ValueError:
                pass
            sess.view = "speed"

        elif cmd == "spitch":
            sess.state["speed_pitch"] = not bool(sess.state.get("speed_pitch", False))
            sess.view = "speed"

        elif cmd == "flt" and len(parts) >= 4:
            if parts[3] in VIDEO_FILTER_MAP:
                sess.state["vfilter"] = parts[3]
            sess.view = "main"

        elif cmd == "out" and len(parts) >= 5 and parts[3] == "s":
            slug = parts[4]
            if slug == "none" or app.outros.get(slug):
                sess.state["outro"] = slug
            sess.view = "main"

        elif cmd == "snd" and len(parts) >= 4:
            mode = parts[3]
            if mode == "replace":
                sess.view = "sound_wait"
                sess.pending_input = "replace_audio"
            elif mode in VIDEO_SOUND_LABELS:
                sess.state["sound_mode"] = mode
                sess.view = "main"
                sess.pending_input = None

        elif cmd == "bb" and len(parts) >= 4:
            _apply_bassboost_callback(sess, parts)

        elif cmd == "cal" and len(parts) >= 4:
            if parts[3] in CIRCLE_ALIGN_LABELS:
                sess.state["circle_align"] = parts[3]
            sess.view = "main"

        elif cmd == "cbg" and len(parts) >= 4:
            if parts[3] in CIRCLE_BG_LABELS:
                sess.state["circle_bg"] = parts[3]
            sess.view = "main"

        elif cmd == "vstr" and len(parts) >= 4:
            val = ":".join(parts[3:])
            if is_valid_video_stretch(val):
                sess.state["video_stretch"] = val
            sess.view = "main"
            sess.pending_input = None

        await app.render_video_session(sess, rec)


# ── Audio Editor Callbacks ────────────────────────────────────────────────────

async def _handle_audio_callback(
    app: BotApp,
    cb_id: str,
    data: str,
    user_id: int,
    chat_id: int,
    message_id: int,
) -> None:
    parts = data.split(":")
    if len(parts) < 3:
        await app.api.answer_callback_query(cb_id)
        return
    sid = parts[1]
    cmd = parts[2]

    async with app.lock_for(f"s:{sid}"):
        sess = await app.db.get_session(sid)
        if not sess or sess.user_id != user_id:
            await app.api.answer_callback_query(cb_id, "Сессия устарела — отправьте файл заново.", show_alert=True)
            return

        if cmd == "close":
            await app.api.answer_callback_query(cb_id)
            await app.db.delete_session(sid)
            await app.api.delete_message(chat_id, message_id)
            return

        rec = await app.db.get_media_file(sess.file_id)
        if not rec or not Path(rec.local_path).exists():
            await app.api.answer_callback_query(cb_id, "Исходный файл был удалён.", show_alert=True)
            return

        if cmd == "go":
            if app.is_rendering(sid):
                await app.api.answer_callback_query(cb_id, "⏳ Уже идёт обработка...")
                return
            await app.api.answer_callback_query(cb_id, "⏳ Обрабатываю...")
            await app.run_audio_export(sess, rec)
            return

        if cmd == "apply_def":
            settings = await app.db.get_user_settings(user_id)
            applied = False
            if settings.default_artist:
                sess.state["artist"] = settings.default_artist
                applied = True
            if settings.default_title:
                sess.state["title"] = settings.default_title
                applied = True
            if settings.default_cover_path and Path(settings.default_cover_path).exists():
                sess.state["cover_path"] = settings.default_cover_path
                sess.preview_file_id = None
                sess.preview_sig = None
                applied = True
            if not applied:
                await app.api.answer_callback_query(
                    cb_id,
                    "Настройки по умолчанию не заданы. Настройте их в /settings!",
                    show_alert=True,
                )
                return
            await app.api.answer_callback_query(cb_id, "✅ Настройки применены")
            await app.render_audio_session(sess, rec)
            return

        if cmd == "uw" and len(parts) >= 4:
            await _handle_underwater_callback(app, cb_id, sess, rec, parts)
            return

        await app.api.answer_callback_query(cb_id)

        if cmd == "back":
            sess.view = "main"
            sess.pending_input = None

        elif cmd == "fmt" and len(parts) >= 4:
            if parts[3] in ("audio", "voice"):
                sess.state["format"] = parts[3]

        elif cmd == "view" and len(parts) >= 4:
            target = parts[3]
            sess.view = target
            pending_map = {
                "bassboost": "bassboost",
                "bb_freq": "bb_freq",
                "underwater": "underwater",
                "uw_range": "uw_range",
                "uw_fin": "uw_fin",
                "uw_fout": "uw_fout",
                "trim": "trim",
                "inp_artist": "artist",
                "inp_title": "title",
                "inp_cover": "cover",
            }
            sess.pending_input = pending_map.get(target)

        elif cmd == "bb" and len(parts) >= 4:
            _apply_bassboost_callback(sess, parts)

        elif cmd == "mst" and len(parts) >= 4:
            if parts[3] in MASTERING_MAP:
                sess.state["mastering"] = parts[3]
            sess.view = "main"

        elif cmd == "slw" and len(parts) >= 4:
            if parts[3] in SLOWED_MAP:
                sess.state["slowed"] = parts[3]
            sess.view = "main"

        elif cmd == "8d" and len(parts) >= 4:
            if parts[3] in AUDIO_8D_MAP:
                sess.state["audio_8d"] = parts[3]
            sess.view = "main"

        elif cmd == "spd" and len(parts) >= 4:
            try:
                val = float(parts[3])
                if 0.5 <= val <= 2.0:
                    sess.state["speed"] = val
            except ValueError:
                pass
            sess.view = "speed"

        elif cmd == "spitch":
            sess.state["speed_pitch"] = not bool(sess.state.get("speed_pitch", False))
            sess.view = "speed"

        elif cmd == "trim" and len(parts) >= 4:
            preset = parts[3]
            dur = max(1.0, rec.duration)
            if preset == "f15":
                sess.state["trim_start"], sess.state["trim_end"] = 0.0, min(15.0, dur)
            elif preset == "f30":
                sess.state["trim_start"], sess.state["trim_end"] = 0.0, min(30.0, dur)
            elif preset == "l15":
                sess.state["trim_start"], sess.state["trim_end"] = max(0.0, dur - 15.0), dur
            elif preset == "l30":
                sess.state["trim_start"], sess.state["trim_end"] = max(0.0, dur - 30.0), dur
            elif preset == "reset":
                sess.state["trim_start"], sess.state["trim_end"] = None, None
            sess.view = "main"
            sess.pending_input = None

        elif cmd == "clr" and len(parts) >= 4:
            fld = parts[3]
            if fld in ("artist", "title"):
                sess.state[fld] = None
            elif fld == "cover":
                sess.state["cover_path"] = None
                sess.preview_file_id = None
                sess.preview_sig = None
            sess.view = "main"
            sess.pending_input = None

        await app.render_audio_session(sess, rec)
