"""
Video & Audio editor callbacks (`v:*`, `a:*`) and session pending text/media inputs
(trim, bassboost, frequency, stretch, fade, underwater interval/transitions, artist/title/cover/audio replace).
"""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import settings
from ..db import EditorSession, cleanup_session_temp_files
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
from ..media.probe import parse_time_interval
from ..media.processor import effective_visual_duration, estimate_effective_duration
from .app import BotApp
from .media_extract import detect_media_payload, extract_photo_file_id, normalize_cover_image


def _effective_duration_for_session(sess: EditorSession, rec: Any, app: BotApp) -> float:
    if sess.editor_type == "video":
        return effective_visual_duration(rec.duration, sess.state, app.outros)
    return max(settings.MIN_TRIM_DURATION_SEC, estimate_effective_duration(rec.duration, sess.state, is_audio=True))


async def _render_session(app: BotApp, sess: EditorSession, rec: Any) -> None:
    if sess.editor_type == "video":
        await app.render_video_session(sess, rec)
    else:
        await app.render_audio_session(sess, rec)


def _unlink_if_session_owned(sid: str, path_raw: str | None) -> None:
    if not path_raw:
        return
    p = Path(str(path_raw))
    if p.name.startswith((f"repaud_{sid}_", f"cover_{sid}_")):
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass


# ── Pending Session Input (Text / Replacement Audio / Cover Photo) ────────────

async def handle_session_pending_input(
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
        detected = detect_media_payload(msg)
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
            _unlink_if_session_owned(sess.sid, sess.state.get("replace_audio_path"))
            sess.state["sound_mode"] = "replace"
            sess.state["replace_audio_path"] = str(dest)
            sess.view = "main"
            sess.pending_input = None
            await app.api.delete_message(chat_id, int(msg["message_id"]))
            await app.render_video_session(sess, rec)
            return True
        if detected:
            sess.pending_input = None
            await app.db.save_session(sess)
            return False
        await app.api.send_message(chat_id, "Отправьте аудиофайл или голосовое, либо нажмите «⬅️ Назад».")
        return True

    # Waiting for cover photo in Audio Editor
    if pending == "cover":
        file_id = extract_photo_file_id(msg)
        if file_id:
            raw_dl = app.config.tmp_dir / f"cov_{sess.sid}_{uuid.uuid4().hex[:6]}"
            dest_jpg = app.config.files_dir / str(sess.user_id) / f"cover_{sess.sid}_{uuid.uuid4().hex[:6]}.jpg"
            try:
                await app.api.download_file(file_id, raw_dl)
                normalize_cover_image(raw_dl, dest_jpg)
            finally:
                raw_dl.unlink(missing_ok=True)
            _unlink_if_session_owned(sess.sid, sess.state.get("cover_path"))
            sess.state["cover_path"] = str(dest_jpg)
            sess.preview_file_id = None
            sess.preview_sig = None
            sess.view = "main"
            sess.pending_input = None
            await app.api.delete_message(chat_id, int(msg["message_id"]))
            await app.render_audio_session(sess, rec)
            return True
        if detect_media_payload(msg):
            sess.pending_input = None
            await app.db.save_session(sess)
            return False
        await app.api.send_message(chat_id, "Пришлите картинку (фото) для обложки или нажмите «⬅️ Назад».")
        return True

    # Any other pending input expects text -> if user sends new media, open fresh editor
    if detect_media_payload(msg):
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
        await _render_session(app, sess, rec)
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
                sess.state["bassboost"] = settings.BASSBOOST_DEFAULT
        sess.view = "bassboost"
        sess.pending_input = "bassboost"
        await app.api.delete_message(chat_id, int(msg["message_id"]))
        await _render_session(app, sess, rec)
        return True

    if pending == "bb_freq":
        try:
            hz = parse_bassboost_freq(text)
        except ValueError as exc:
            await app.api.send_message(chat_id, f"⚠️ {exc}")
            return True
        sess.state["bb_freq"] = hz
        if int(sess.state.get("bassboost") or 0) <= 0:
            sess.state["bassboost"] = settings.BASSBOOST_DEFAULT
        sess.view = "bassboost"
        sess.pending_input = "bassboost"
        await app.api.delete_message(chat_id, int(msg["message_id"]))
        await _render_session(app, sess, rec)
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
        sess.state[pending] = text[: settings.MAX_TAG_TEXT_LEN]
        sess.view = "main"
        sess.pending_input = None
        await app.api.delete_message(chat_id, int(msg["message_id"]))
        await app.render_audio_session(sess, rec)
        return True

    return False


# ── Shared Effect Studio Sub-Handlers ─────────────────────────────────────────

def _apply_bassboost_callback(sess: EditorSession, parts: list[str]) -> None:
    if len(parts) < 4:
        return
    sub = parts[3]
    bmin, bmax = settings.BASSBOOST_MIN, settings.BASSBOOST_MAX
    fmin, fmax = settings.BASSBOOST_FREQ_MIN, settings.BASSBOOST_FREQ_MAX
    bdef = settings.BASSBOOST_DEFAULT

    if sub == "off":
        sess.state["bassboost"] = 0
    elif sub == "st" and len(parts) >= 5:
        apply_bassboost_style(sess.state, parts[4])
    elif sub == "lv" and len(parts) >= 5 and parts[4].isdigit():
        val = int(parts[4])
        sess.state["bassboost"] = 0 if val <= 0 else max(bmin, min(bmax, val))
    elif sub == "drv":
        cfg = get_bassboost_config(sess.state)
        nxt = BASSBOOST_DRIVE_ORDER[(BASSBOOST_DRIVE_ORDER.index(cfg.drive) + 1) % len(BASSBOOST_DRIVE_ORDER)]
        sess.state["bb_drive"] = nxt
        if cfg.level <= 0:
            sess.state["bassboost"] = bdef
    elif sub == "wid":
        cfg = get_bassboost_config(sess.state)
        nxt = BASSBOOST_WIDTH_ORDER[(BASSBOOST_WIDTH_ORDER.index(cfg.width) + 1) % len(BASSBOOST_WIDTH_ORDER)]
        sess.state["bb_width"] = nxt
        if cfg.level <= 0:
            sess.state["bassboost"] = bdef
    elif sub == "lim":
        cfg = get_bassboost_config(sess.state)
        sess.state["bb_limiter"] = not cfg.limiter
        if cfg.level <= 0:
            sess.state["bassboost"] = bdef
    elif sub == "cut":
        cfg = get_bassboost_config(sess.state)
        sess.state["bb_cut_highs"] = not cfg.cut_highs
        if cfg.level <= 0:
            sess.state["bassboost"] = bdef
    elif sub == "frq" and len(parts) >= 5 and parts[4].isdigit():
        sess.state["bb_freq"] = max(fmin, min(fmax, int(parts[4])))
        if int(sess.state.get("bassboost") or 0) <= 0:
            sess.state["bassboost"] = bdef
    elif sub.isdigit():
        val = int(sub)
        sess.state["bassboost"] = 0 if val <= 0 else max(bmin, min(bmax, val))
    sess.view = "bassboost"
    sess.pending_input = "bassboost"


async def _handle_underwater_callback(
    app: BotApp,
    cb_id: str,
    sess: EditorSession,
    rec: Any,
    parts: list[str],
) -> None:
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
        val = min(DEFAULT_FADE_SEC, max(settings.MIN_FADE_SEC, round(seg_dur / 2.0, 1)))
        sess.state["uw_fade_in"] = val
        sess.state["uw_fade_out"] = val
        if cfg.mode == "none":
            sess.state["underwater"] = "classic"
    elif sub == "tin":
        if cfg.fade_in > 0:
            sess.state["uw_fade_in"] = 0.0
        else:
            avail = max(0.0, round(seg_dur - cfg.fade_out, 1))
            if avail < settings.MIN_FADE_SEC:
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
            if avail < settings.MIN_FADE_SEC:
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


async def _handle_fade_callback(
    app: BotApp,
    cb_id: str,
    sess: EditorSession,
    rec: Any,
    parts: list[str],
) -> None:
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
        val = min(DEFAULT_FADE_SEC, max(settings.MIN_FADE_SEC, round(eff_dur / 2.0, 1)))
        sess.state["fade_in"] = val
        sess.state["fade_out"] = val
    elif sub == "tin":
        if fi > 0:
            sess.state["fade_in"] = 0.0
        else:
            avail = max(0.0, round(eff_dur - fo, 1))
            if avail < settings.MIN_FADE_SEC:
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
            if avail < settings.MIN_FADE_SEC:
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
            validated = validate_single_fade(side, float(parts[5]), other, eff_dur)
        except ValueError as exc:
            await app.api.answer_callback_query(cb_id, str(exc)[:195], show_alert=True)
            return
        sess.state["fade_in" if side == "in" else "fade_out"] = validated

    sess.view = "fade"
    sess.pending_input = "fade"
    await app.api.answer_callback_query(cb_id)
    await app.render_video_session(sess, rec)


# ── Video Editor Callbacks (`v:*`) ────────────────────────────────────────────

async def handle_video_callback(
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
    lock_key = f"s:{sid}"
    closed = False

    try:
        async with app.lock_for(lock_key):
            sess = await app.db.get_session(sid)
            if not sess or sess.user_id != user_id:
                await app.api.answer_callback_query(cb_id, "Сессия устарела — отправьте файл заново.", show_alert=True)
                return

            if cmd == "close":
                await app.api.answer_callback_query(cb_id)
                await app.db.delete_session(sid)
                await app.api.delete_message(chat_id, message_id)
                closed = True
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
                await _handle_fade_callback(app, cb_id, sess, rec, parts)
                return

            await app.api.answer_callback_query(cb_id)

            if cmd == "back":
                sess.view = "main"
                sess.pending_input = None
            elif cmd == "fmt" and len(parts) >= 4:
                if parts[3] in ("circle", "video", "gif", "voice", "mp3"):
                    sess.state["format"] = parts[3]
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
                if target in ("trim", "bassboost", "bb_freq", "stretch", "fade", "fade_in", "fade_out", "underwater", "uw_range", "uw_fin", "uw_fout"):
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
                    if settings.SPEED_MIN <= val <= settings.SPEED_MAX:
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
    finally:
        if closed:
            app.release_lock(lock_key)


# ── Audio Editor Callbacks (`a:*`) ────────────────────────────────────────────

async def handle_audio_callback(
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
    lock_key = f"s:{sid}"
    closed = False

    try:
        async with app.lock_for(lock_key):
            sess = await app.db.get_session(sid)
            if not sess or sess.user_id != user_id:
                await app.api.answer_callback_query(cb_id, "Сессия устарела — отправьте файл заново.", show_alert=True)
                return

            if cmd == "close":
                await app.api.answer_callback_query(cb_id)
                await app.db.delete_session(sid)
                await app.api.delete_message(chat_id, message_id)
                closed = True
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
                user_cfg = await app.db.get_user_settings(user_id)
                applied = False
                if user_cfg.default_artist:
                    sess.state["artist"] = user_cfg.default_artist
                    applied = True
                if user_cfg.default_title:
                    sess.state["title"] = user_cfg.default_title
                    applied = True
                if user_cfg.default_cover_path and Path(user_cfg.default_cover_path).exists():
                    _unlink_if_session_owned(sess.sid, sess.state.get("cover_path"))
                    sess.state["cover_path"] = user_cfg.default_cover_path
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
                    if settings.SPEED_MIN <= val <= settings.SPEED_MAX:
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
                    _unlink_if_session_owned(sess.sid, sess.state.get("cover_path"))
                    sess.state["cover_path"] = None
                    sess.preview_file_id = None
                    sess.preview_sig = None
                sess.view = "main"
                sess.pending_input = None

            await app.render_audio_session(sess, rec)
    finally:
        if closed:
            app.release_lock(lock_key)
