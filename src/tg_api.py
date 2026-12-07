"""
Async Telegram Bot API 10.5 HTTP client built on aiohttp.

Supports Rich Messages (`sendRichMessage`, `editMessageText(rich_message=...)`),
multipart `attach://` uploads inside `InputRichBlockPhoto`, classic media methods,
long-polling (`getUpdates`), and file downloads.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import json
import logging
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiohttp

import settings

log = logging.getLogger(__name__)


class TelegramAPIError(Exception):
    def __init__(
        self,
        method: str,
        error_code: int,
        description: str,
        parameters: dict[str, Any] | None = None,
    ) -> None:
        self.method = method
        self.error_code = error_code
        self.description = description
        self.parameters = parameters or {}
        super().__init__(f"Telegram API error [{error_code}] on {method}: {description}")

    @property
    def is_not_modified(self) -> bool:
        return "message is not modified" in self.description.lower()

    @property
    def retry_after(self) -> int | None:
        val = self.parameters.get("retry_after")
        return int(val) if val is not None else None


@dataclass
class UploadFile:
    path: Path
    filename: str | None = None
    content_type: str = "application/octet-stream"


class BotAPI:
    def __init__(
        self,
        token: str,
        api_url: str = settings.DEFAULT_BOT_API_URL,
        timeout_sec: float = settings.HTTP_TIMEOUT_SEC,
    ) -> None:
        self.token = token
        self.api_url = api_url.rstrip("/")
        self.base_url = f"{self.api_url}/bot{self.token}"
        self.file_base_url = f"{self.api_url}/file/bot{self.token}"
        self._timeout = aiohttp.ClientTimeout(total=timeout_sec)
        self._session: aiohttp.ClientSession | None = None

    async def start(self) -> None:
        if self._session is None or self._session.closed:
            connector = aiohttp.TCPConnector(limit=settings.HTTP_CONNECTION_LIMIT)
            self._session = aiohttp.ClientSession(connector=connector, timeout=self._timeout)

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
        self._session = None

    @property
    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            raise RuntimeError("BotAPI session is not started")
        return self._session

    async def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        files: dict[str, UploadFile] | None = None,
        *,
        timeout: float | None = None,
        retries: int = settings.API_MAX_RETRIES,
    ) -> Any:
        url = f"{self.base_url}/{method}"
        clean_params = {k: v for k, v in (params or {}).items() if v is not None}
        req_timeout = aiohttp.ClientTimeout(total=timeout) if timeout is not None else self._timeout

        for attempt in range(retries + 1):
            try:
                if files:
                    form = aiohttp.FormData(quote_fields=False)
                    for k, v in clean_params.items():
                        if isinstance(v, (dict, list)):
                            form.add_field(k, json.dumps(v, ensure_ascii=False))
                        elif isinstance(v, bool):
                            form.add_field(k, "true" if v else "false")
                        else:
                            form.add_field(k, str(v))
                    open_handles = []
                    try:
                        for field_name, ufile in files.items():
                            fh = open(ufile.path, "rb")
                            open_handles.append(fh)
                            form.add_field(
                                field_name,
                                fh,
                                filename=ufile.filename or ufile.path.name,
                                content_type=ufile.content_type,
                            )
                        async with self.session.post(url, data=form, timeout=req_timeout) as resp:
                            data = await resp.json(content_type=None)
                    finally:
                        for fh in open_handles:
                            fh.close()
                else:
                    async with self.session.post(url, json=clean_params, timeout=req_timeout) as resp:
                        data = await resp.json(content_type=None)

                if data.get("ok"):
                    return data.get("result")

                err = TelegramAPIError(
                    method=method,
                    error_code=int(data.get("error_code", 0)),
                    description=str(data.get("description", "Unknown error")),
                    parameters=data.get("parameters"),
                )
                if err.error_code == 429 and err.retry_after and attempt < retries:
                    wait = min(err.retry_after + 0.5, 30.0)
                    log.warning("Rate limited on %s, retrying after %.1fs", method, wait)
                    await asyncio.sleep(wait)
                    continue
                raise err

            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                if attempt < retries:
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue
                raise exc

    # ── Core Bot methods ──────────────────────────────────────────────────────

    async def get_me(self) -> dict[str, Any]:
        return await self.call("getMe")

    async def get_updates(
        self,
        offset: int | None = None,
        timeout: int = settings.POLLING_TIMEOUT_SEC,
        allowed_updates: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        return await self.call(
            "getUpdates",
            {
                "offset": offset,
                "timeout": timeout,
                "allowed_updates": allowed_updates or ["message", "callback_query"],
            },
            timeout=timeout + 15,
            retries=1,
        )

    async def delete_webhook(self, drop_pending_updates: bool = False) -> bool:
        return await self.call("deleteWebhook", {"drop_pending_updates": drop_pending_updates})

    async def set_my_commands(self, commands: list[dict[str, Any]]) -> bool:
        return await self.call("setMyCommands", {"commands": commands})

    async def set_my_settings(self, **kwargs: Any) -> bool:
        return await self.call("setMySettings", kwargs)

    async def send_chat_action(self, chat_id: int, action: str) -> bool:
        try:
            return await self.call("sendChatAction", {"chat_id": chat_id, "action": action}, retries=0)
        except Exception:
            return False

    async def answer_callback_query(
        self,
        callback_query_id: str,
        text: str | None = None,
        show_alert: bool = False,
    ) -> bool:
        try:
            return await self.call(
                "answerCallbackQuery",
                {
                    "callback_query_id": callback_query_id,
                    "text": text,
                    "show_alert": show_alert if text else None,
                },
                retries=0,
            )
        except TelegramAPIError as exc:
            log.debug("answerCallbackQuery ignored: %s", exc)
            return False

    # ── Rich Messages (Bot API 10.1–10.5) ─────────────────────────────────────

    async def send_rich_message(
        self,
        chat_id: int,
        rich_message: dict[str, Any],
        *,
        files: dict[str, UploadFile] | None = None,
        reply_to_message_id: int | None = None,
        disable_notification: bool = False,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "chat_id": chat_id,
            "rich_message": rich_message,
            "disable_notification": disable_notification or None,
        }
        if reply_to_message_id is not None:
            params["reply_parameters"] = {"message_id": reply_to_message_id}
        return await self.call("sendRichMessage", params, files=files)

    async def edit_rich_message(
        self,
        chat_id: int,
        message_id: int,
        rich_message: dict[str, Any],
        *,
        files: dict[str, UploadFile] | None = None,
    ) -> dict[str, Any] | None:
        params: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "rich_message": rich_message,
        }
        try:
            return await self.call("editMessageText", params, files=files)
        except TelegramAPIError as exc:
            if exc.is_not_modified:
                return None
            raise

    async def send_message(
        self,
        chat_id: int,
        text: str,
        *,
        parse_mode: str | None = None,
        reply_markup: dict[str, Any] | None = None,
        reply_to_message_id: int | None = None,
        disable_notification: bool = False,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": parse_mode,
            "reply_markup": reply_markup,
            "disable_notification": disable_notification or None,
        }
        if reply_to_message_id is not None:
            params["reply_parameters"] = {"message_id": reply_to_message_id}
        return await self.call("sendMessage", params)

    async def delete_message(self, chat_id: int, message_id: int) -> bool:
        try:
            return await self.call(
                "deleteMessage",
                {"chat_id": chat_id, "message_id": message_id},
                retries=0,
            )
        except TelegramAPIError:
            return False

    # ── Media Sending ─────────────────────────────────────────────────────────

    async def send_video_note(
        self,
        chat_id: int,
        video_path: Path,
        *,
        duration: int | None = None,
        length: int | None = None,
        thumbnail_path: Path | None = None,
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        files: dict[str, UploadFile] = {
            "video_note": UploadFile(video_path, video_path.name, "video/mp4")
        }
        params: dict[str, Any] = {
            "chat_id": chat_id,
            "duration": duration,
            "length": length,
            "reply_markup": reply_markup,
        }
        if thumbnail_path and thumbnail_path.exists():
            files["thumbnail"] = UploadFile(thumbnail_path, "thumb.jpg", "image/jpeg")
            params["thumbnail"] = "attach://thumbnail"
        return await self.call("sendVideoNote", params, files=files, timeout=settings.MEDIA_UPLOAD_TIMEOUT_SEC)

    async def send_video(
        self,
        chat_id: int,
        video_path: Path,
        *,
        duration: int | None = None,
        width: int | None = None,
        height: int | None = None,
        has_spoiler: bool = False,
        caption: str | None = None,
        thumbnail_path: Path | None = None,
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        files: dict[str, UploadFile] = {
            "video": UploadFile(video_path, video_path.name, "video/mp4")
        }
        params: dict[str, Any] = {
            "chat_id": chat_id,
            "duration": duration,
            "width": width,
            "height": height,
            "supports_streaming": True,
            "has_spoiler": has_spoiler or None,
            "caption": caption,
            "reply_markup": reply_markup,
        }
        if thumbnail_path and thumbnail_path.exists():
            files["thumbnail"] = UploadFile(thumbnail_path, "thumb.jpg", "image/jpeg")
            params["thumbnail"] = "attach://thumbnail"
        return await self.call("sendVideo", params, files=files, timeout=settings.MEDIA_UPLOAD_TIMEOUT_SEC)

    async def send_animation(
        self,
        chat_id: int,
        animation_path: Path,
        *,
        duration: int | None = None,
        width: int | None = None,
        height: int | None = None,
        caption: str | None = None,
        thumbnail_path: Path | None = None,
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        ctype = "image/gif" if animation_path.suffix.lower() == ".gif" else "video/mp4"
        files: dict[str, UploadFile] = {
            "animation": UploadFile(animation_path, animation_path.name, ctype)
        }
        params: dict[str, Any] = {
            "chat_id": chat_id,
            "duration": duration,
            "width": width,
            "height": height,
            "caption": caption,
            "reply_markup": reply_markup,
        }
        if thumbnail_path and thumbnail_path.exists():
            files["thumbnail"] = UploadFile(thumbnail_path, "thumb.jpg", "image/jpeg")
            params["thumbnail"] = "attach://thumbnail"
        return await self.call("sendAnimation", params, files=files, timeout=settings.MEDIA_UPLOAD_TIMEOUT_SEC)

    async def send_voice(
        self,
        chat_id: int,
        voice_path: Path,
        *,
        duration: int | None = None,
        caption: str | None = None,
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        files: dict[str, UploadFile] = {
            "voice": UploadFile(voice_path, voice_path.name, "audio/ogg")
        }
        params: dict[str, Any] = {
            "chat_id": chat_id,
            "duration": duration,
            "caption": caption,
            "reply_markup": reply_markup,
        }
        return await self.call("sendVoice", params, files=files, timeout=settings.MEDIA_UPLOAD_TIMEOUT_SEC)

    async def send_audio(
        self,
        chat_id: int,
        audio_path: Path,
        *,
        duration: int | None = None,
        performer: str | None = None,
        title: str | None = None,
        caption: str | None = None,
        thumbnail_path: Path | None = None,
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        files: dict[str, UploadFile] = {
            "audio": UploadFile(audio_path, audio_path.name, "audio/mpeg")
        }
        params: dict[str, Any] = {
            "chat_id": chat_id,
            "duration": duration,
            "performer": performer,
            "title": title,
            "caption": caption,
            "reply_markup": reply_markup,
        }
        if thumbnail_path and thumbnail_path.exists():
            files["thumbnail"] = UploadFile(thumbnail_path, "thumb.jpg", "image/jpeg")
            params["thumbnail"] = "attach://thumbnail"
        return await self.call("sendAudio", params, files=files, timeout=settings.MEDIA_UPLOAD_TIMEOUT_SEC)

    # ── File Download ─────────────────────────────────────────────────────────

    async def get_file(self, file_id: str) -> dict[str, Any]:
        return await self.call("getFile", {"file_id": file_id})

    async def download_file(
        self,
        file_id: str,
        dest_path: Path,
        *,
        on_progress: Callable[[int, int | None], Awaitable[None]] | None = None,
    ) -> Path:
        info = await self.get_file(file_id)
        remote_path = info.get("file_path")
        if not remote_path:
            raise RuntimeError("Telegram getFile returned no file_path")
        expected_total = int(info.get("file_size") or 0) or None

        # Support Local Bot API Server where file_path is an absolute local path
        local_candidate = Path(remote_path)
        if local_candidate.is_absolute() and local_candidate.exists():
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            total_sz = local_candidate.stat().st_size
            await asyncio.to_thread(shutil.copy2, local_candidate, dest_path)
            if on_progress:
                await on_progress(total_sz, total_sz)
            return dest_path

        url = f"{self.file_base_url}/{remote_path.lstrip('/')}"
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        async with self.session.get(url, timeout=aiohttp.ClientTimeout(total=settings.MEDIA_UPLOAD_TIMEOUT_SEC)) as resp:
            resp.raise_for_status()
            total_sz = int(resp.headers.get("Content-Length") or 0) or expected_total
            downloaded = 0
            with open(dest_path, "wb") as out:
                async for chunk in resp.content.iter_chunked(settings.DOWNLOAD_CHUNK_BYTES):
                    out.write(chunk)
                    downloaded += len(chunk)
                    if on_progress:
                        await on_progress(downloaded, total_sz)
        return dest_path
