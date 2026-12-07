"""
Incoming media detection (standard Telegram messages & Bot API 10.5 Rich Messages),
cover normalization, and media upload ingestion with live progress card.
"""
from __future__ import annotations

import logging
import uuid
from pathlib import Path
from typing import Any

from PIL import Image

import settings
from ..media.probe import extract_audio_tags_and_cover, probe_media
from ..ui.progress import LiveProgressReporter
from .app import BotApp

log = logging.getLogger(__name__)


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
    if mime.startswith(settings.AUDIO_MIME_PREFIXES) or ext in settings.AUDIO_EXTS:
        return "audio", doc, ext or ".mp3"
    if mime.startswith(settings.VIDEO_MIME_PREFIXES) or ext in settings.VIDEO_EXTS:
        return "video", doc, ext or ".mp4"
    return None


def detect_media_payload(msg: dict[str, Any]) -> tuple[str, dict[str, Any], str] | None:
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


def extract_photo_file_id(msg: dict[str, Any]) -> str | None:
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


def normalize_cover_image(src: Path, dest_jpg: Path) -> Path:
    im = Image.open(src).convert("RGB")
    im.thumbnail((settings.COVER_MAX_DIM, settings.COVER_MAX_DIM), Image.Resampling.LANCZOS)
    dest_jpg.parent.mkdir(parents=True, exist_ok=True)
    im.save(dest_jpg, format="JPEG", quality=90)
    return dest_jpg


async def handle_media_upload(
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

            if cover_path is None:
                thumb = obj.get("thumbnail") or obj.get("thumb")
                if isinstance(thumb, dict) and thumb.get("file_id"):
                    raw_th = app.config.tmp_dir / f"th_{uid}"
                    try:
                        await app.api.download_file(thumb["file_id"], raw_th)
                        cover_path = normalize_cover_image(raw_th, user_dir / f"{uid}_cover.jpg")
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
