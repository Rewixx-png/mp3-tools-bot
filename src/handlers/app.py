"""
Core BotApp coordinator: manages Editor Sessions, live preview generation with
Telegram file_id caching, FFmpeg render execution, and per-session concurrency locks.
"""
from __future__ import annotations

import asyncio
import logging
import shutil
import uuid
from pathlib import Path
from typing import Any

import settings
from ..config import Config
from ..db import Database, EditorSession, MediaRecord
from ..media.outros import OutroManager
from ..media.preview import generate_video_preview_image
from ..media.probe import format_duration
from ..media.processor import RenderProgress, render_audio, render_video
from ..rich import extract_first_photo_file_id
from ..tg_api import BotAPI, UploadFile
from ..ui.audio_editor import default_audio_state, render_audio_editor_view
from ..ui.progress import (
    LiveProgressReporter,
    summarize_audio_effects,
    summarize_video_effects,
)
from ..ui.video_editor import (
    default_video_state,
    render_video_editor_view,
    video_preview_signature,
)

log = logging.getLogger(__name__)


class BotApp:
    def __init__(self, config: Config, api: BotAPI, db: Database, outros: OutroManager) -> None:
        self.config = config
        self.api = api
        self.db = db
        self.outros = outros
        self._session_locks: dict[str, asyncio.Lock] = {}
        self._rendering: set[str] = set()
        self._render_semaphore = asyncio.Semaphore(max(1, config.max_concurrent_renders))

    def lock_for(self, key: str) -> asyncio.Lock:
        lock = self._session_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._session_locks[key] = lock
        return lock

    def release_lock(self, key: str) -> None:
        lock = self._session_locks.get(key)
        if lock is not None and not lock.locked():
            self._session_locks.pop(key, None)

    def is_rendering(self, sid: str) -> bool:
        return sid in self._rendering

    # ── Open Editor from MediaRecord ──────────────────────────────────────────

    async def open_editor_for_record(
        self,
        *,
        user_id: int,
        chat_id: int,
        rec: MediaRecord,
        replace_message_id: int | None = None,
    ) -> EditorSession:
        await self.db.clear_user_pending_inputs(user_id)
        is_video = rec.kind in ("video", "video_note")
        editor_type = "video" if is_video else "audio"
        state = default_video_state(rec.kind) if is_video else default_audio_state(rec)

        sess = await self.db.create_session(
            user_id=user_id,
            chat_id=chat_id,
            message_id=replace_message_id or 0,
            file_id=rec.id,
            editor_type=editor_type,
            state=state,
        )

        if is_video:
            await self.render_video_session(sess, rec, send_new=(replace_message_id is None))
        else:
            await self.render_audio_session(sess, rec, send_new=(replace_message_id is None))
        return sess

    # ── Video Editor Rendering (Send / Edit with Cached Preview) ──────────────

    async def render_video_session(
        self,
        sess: EditorSession,
        rec: MediaRecord,
        *,
        send_new: bool = False,
    ) -> None:
        files: dict[str, UploadFile] | None = None
        photo_media: str | None = None
        tmp_preview: Path | None = None
        new_sig: str | None = None

        if sess.view == "main":
            sig = video_preview_signature(sess.state)
            if sig is not None:
                if sig == sess.preview_sig and sess.preview_file_id:
                    photo_media = sess.preview_file_id
                else:
                    source = Path(rec.local_path)
                    if source.exists():
                        tmp_preview = self.config.tmp_dir / f"prev_{sess.sid}_{uuid.uuid4().hex[:6]}.jpg"
                        try:
                            await generate_video_preview_image(
                                source,
                                tmp_preview,
                                duration=rec.duration,
                                fmt=sess.state.get("format", "circle"),
                                rotation=int(sess.state.get("rotation", 0)),
                                mirror=bool(sess.state.get("mirror", False)),
                                vfilter=str(sess.state.get("vfilter", "none")),
                                circle_fit=str(sess.state.get("circle_fit", "crop")),
                                circle_align=str(sess.state.get("circle_align", "center")),
                                circle_bg=str(sess.state.get("circle_bg", "original")),
                                video_stretch=str(sess.state.get("video_stretch", "none")),
                                trim_start=float(sess.state.get("trim_start") or 0.0),
                            )
                            photo_media = "attach://preview"
                            files = {"preview": UploadFile(tmp_preview, "preview.jpg", "image/jpeg")}
                            new_sig = sig
                        except Exception as exc:
                            log.warning("Failed to generate video preview for %s: %s", sess.sid, exc)

        rm = render_video_editor_view(sess, rec, self.outros, photo_media=photo_media)

        try:
            if send_new or not sess.message_id:
                msg = await self.api.send_rich_message(sess.chat_id, rm, files=files)
                sess.message_id = int(msg["message_id"])
            else:
                msg = await self.api.edit_rich_message(sess.chat_id, sess.message_id, rm, files=files)
        finally:
            if tmp_preview and tmp_preview.exists():
                tmp_preview.unlink(missing_ok=True)

        if new_sig and msg:
            fid = extract_first_photo_file_id(msg)
            if fid:
                sess.preview_file_id = fid
                sess.preview_sig = new_sig

        await self.db.save_session(sess)

    # ── Audio Editor Rendering (Send / Edit with Cached Cover) ────────────────

    async def render_audio_session(
        self,
        sess: EditorSession,
        rec: MediaRecord,
        *,
        send_new: bool = False,
    ) -> None:
        files: dict[str, UploadFile] | None = None
        cover_media: str | None = None
        new_sig: str | None = None

        need_cover = sess.view in ("main", "inp_cover")
        cover_raw = sess.state.get("cover_path")
        if need_cover and cover_raw and Path(cover_raw).exists():
            if cover_raw == sess.preview_sig and sess.preview_file_id:
                cover_media = sess.preview_file_id
            else:
                cover_media = "attach://cover"
                files = {"cover": UploadFile(Path(cover_raw), "cover.jpg", "image/jpeg")}
                new_sig = cover_raw

        rm = render_audio_editor_view(sess, rec, cover_media=cover_media)

        if send_new or not sess.message_id:
            msg = await self.api.send_rich_message(sess.chat_id, rm, files=files)
            sess.message_id = int(msg["message_id"])
        else:
            msg = await self.api.edit_rich_message(sess.chat_id, sess.message_id, rm, files=files)

        if new_sig and msg:
            fid = extract_first_photo_file_id(msg)
            if fid:
                sess.preview_file_id = fid
                sess.preview_sig = new_sig

        await self.db.save_session(sess)

    # ── Export / Preview Execution ────────────────────────────────────────────

    async def run_video_export(
        self,
        sess: EditorSession,
        rec: MediaRecord,
        *,
        preview_only: bool = False,
    ) -> None:
        if sess.sid in self._rendering:
            return
        self._rendering.add(sess.sid)
        fmt = sess.state.get("format", "circle")
        action_map = {
            "circle": "upload_video_note",
            "video": "upload_video",
            "gif": "upload_video",
            "voice": "upload_voice",
            "mp3": "upload_document",
        }
        title_labels = {
            "circle": "⭕ Кружок",
            "video": "🎬 Видео",
            "gif": "🎞 GIF",
            "voice": "🎤 Голосовое",
            "mp3": "🎵 MP3",
        }
        prev_sec = int(settings.VIDEO_PREVIEW_DURATION_SEC)
        title = f"👁 Превью ({prev_sec} сек)" if preview_only else f"Создание: {title_labels.get(fmt, 'файл')}"
        effects = summarize_video_effects(sess.state, self.outros)
        reporter = LiveProgressReporter(
            self.api,
            sess.chat_id,
            title,
            chat_action=action_map.get(fmt, "upload_video"),
            effects_summary=effects,
        )
        queued = self._render_semaphore.locked()
        await reporter.start("⏳ В очереди на обработку..." if queued else "🔧 Подготовка FFmpeg", percent=0.0 if queued else 1.0)

        work_dir = self.config.tmp_dir / f"job_{sess.sid}_{uuid.uuid4().hex[:6]}"
        dismiss_kb = (
            {"inline_keyboard": [[{"text": "🗑 Скрыть превью", "callback_data": "delmsg"}]]}
            if preview_only
            else None
        )

        async def _on_render_progress(ev: RenderProgress) -> None:
            await reporter.update(
                stage=ev.stage,
                percent=ev.percent,
                current_sec=ev.current_sec,
                total_sec=ev.total_sec,
                speed_x=ev.speed_x,
                fps=ev.fps,
                size_bytes=ev.size_bytes,
                eta_sec=ev.eta_sec,
                force=ev.force,
            )

        try:
            async with self._render_semaphore:
                if queued:
                    await reporter.update(stage="🔧 Подготовка FFmpeg", percent=1.0, force=True)
                res = await render_video(
                    Path(rec.local_path),
                    work_dir,
                    duration=rec.duration,
                    has_audio=rec.has_audio,
                    state=sess.state,
                    outros=self.outros,
                    preview_only=preview_only,
                    on_progress=_on_render_progress,
                )

            out_size = res.path.stat().st_size if res.path.exists() else None
            res_info = (
                f"{res.width} × {res.height} · {format_duration(res.duration)}"
                if res.width and res.height
                else format_duration(res.duration)
            )
            await reporter.update(
                stage="📤 Отправка в Telegram",
                percent=98.0,
                size_bytes=out_size,
                resolution=res_info,
                force=True,
            )
            await self.api.send_chat_action(sess.chat_id, action_map.get(fmt, "upload_video"))
            if fmt == "circle":
                await self.api.send_video_note(
                    sess.chat_id,
                    res.path,
                    duration=res.duration,
                    length=res.width or settings.CIRCLE_SIZE,
                    thumbnail_path=res.thumbnail_path,
                    reply_markup=dismiss_kb,
                )
            elif fmt == "video":
                await self.api.send_video(
                    sess.chat_id,
                    res.path,
                    duration=res.duration,
                    width=res.width or None,
                    height=res.height or None,
                    has_spoiler=bool(sess.state.get("has_spoiler")) and not preview_only,
                    caption=f"👁 Превью ({prev_sec} сек)" if preview_only else None,
                    thumbnail_path=res.thumbnail_path,
                    reply_markup=dismiss_kb,
                )
            elif fmt == "gif":
                await self.api.send_animation(
                    sess.chat_id,
                    res.path,
                    duration=res.duration,
                    width=res.width or None,
                    height=res.height or None,
                    caption=f"👁 Превью ({prev_sec} сек)" if preview_only else None,
                    thumbnail_path=res.thumbnail_path,
                    reply_markup=dismiss_kb,
                )
            elif fmt == "voice":
                await self.api.send_voice(sess.chat_id, res.path, duration=res.duration)
            else:  # mp3
                await self.api.send_audio(
                    sess.chat_id,
                    res.path,
                    duration=res.duration,
                    title=Path(rec.original_name).stem,
                )
        except Exception as exc:
            log.exception("Video export failed (sid=%s, fmt=%s)", sess.sid, fmt)
            await self.api.send_message(sess.chat_id, f"❌ Не удалось обработать видео: {exc}")
        finally:
            self._rendering.discard(sess.sid)
            await reporter.close()
            shutil.rmtree(work_dir, ignore_errors=True)

    async def run_audio_export(self, sess: EditorSession, rec: MediaRecord) -> None:
        if sess.sid in self._rendering:
            return
        self._rendering.add(sess.sid)
        fmt = sess.state.get("format", "audio")
        action = "upload_voice" if fmt == "voice" else "upload_document"
        title = "Создание: 🎤 Голосовое" if fmt == "voice" else "Создание: 🎵 MP3"
        effects = summarize_audio_effects(sess.state)
        reporter = LiveProgressReporter(
            self.api,
            sess.chat_id,
            title,
            chat_action=action,
            effects_summary=effects,
        )
        queued = self._render_semaphore.locked()
        await reporter.start("⏳ В очереди на обработку..." if queued else "🔧 Подготовка FFmpeg", percent=0.0 if queued else 1.0)
        work_dir = self.config.tmp_dir / f"job_{sess.sid}_{uuid.uuid4().hex[:6]}"

        async def _on_render_progress(ev: RenderProgress) -> None:
            await reporter.update(
                stage=ev.stage,
                percent=ev.percent,
                current_sec=ev.current_sec,
                total_sec=ev.total_sec,
                speed_x=ev.speed_x,
                fps=ev.fps,
                size_bytes=ev.size_bytes,
                eta_sec=ev.eta_sec,
                force=ev.force,
            )

        try:
            async with self._render_semaphore:
                if queued:
                    await reporter.update(stage="🔧 Подготовка FFmpeg", percent=1.0, force=True)
                res = await render_audio(
                    Path(rec.local_path),
                    work_dir,
                    duration=rec.duration,
                    state=sess.state,
                    on_progress=_on_render_progress,
                )
            out_size = res.path.stat().st_size if res.path.exists() else None
            await reporter.update(
                stage="📤 Отправка в Telegram",
                percent=98.0,
                size_bytes=out_size,
                resolution=format_duration(res.duration),
                force=True,
            )
            await self.api.send_chat_action(sess.chat_id, action)
            if fmt == "voice":
                await self.api.send_voice(sess.chat_id, res.path, duration=res.duration)
            else:
                artist = sess.state.get("artist")
                title = sess.state.get("title") or Path(rec.original_name).stem
                safe_name = f"{artist} - {title}" if artist else title
                safe_name = (
                    "".join(c for c in safe_name if c not in '/\\:*?"<>|').strip()[: settings.MAX_FILENAME_LEN]
                    or "track"
                )
                final_named = res.path.with_name(f"{safe_name}.mp3")
                res.path.rename(final_named)
                await self.api.send_audio(
                    sess.chat_id,
                    final_named,
                    duration=res.duration,
                    performer=artist,
                    title=title,
                    thumbnail_path=res.thumbnail_path,
                )
        except Exception as exc:
            log.exception("Audio export failed (sid=%s, fmt=%s)", sess.sid, fmt)
            await self.api.send_message(sess.chat_id, f"❌ Не удалось обработать аудио: {exc}")
        finally:
            self._rendering.discard(sess.sid)
            await reporter.close()
            shutil.rmtree(work_dir, ignore_errors=True)
