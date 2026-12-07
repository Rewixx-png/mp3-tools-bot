#!/usr/bin/env python3
"""
MP3 & Media Tools Telegram Bot (Bot API 10.5 Rich Messages).
"""
from __future__ import annotations

import asyncio
import logging
import shutil
import signal
import sys

import settings
from src.config import Config
from src.db import Database
from src.handlers.app import BotApp
from src.handlers.router import handle_update
from src.media.outros import OutroManager
from src.tg_api import BotAPI


async def run_bot() -> None:
    cfg = Config.load()
    logging.basicConfig(
        level=getattr(logging, cfg.log_level, logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )
    log = logging.getLogger("bot")

    if not cfg.bot_token or cfg.bot_token == "your_telegram_bot_token_here":
        log.error("BOT_TOKEN не задан! Скопируйте .env.example в .env и впишите токен от @BotFather.")
        sys.exit(1)

    db = Database(cfg.db_path)
    api = BotAPI(cfg.bot_token, api_url=cfg.bot_api_url)
    outros = OutroManager(cfg.outros_dir, cfg.builtin_outros_dir)

    await db.start()
    stale_removed = await db.cleanup_stale_sessions(cfg.session_ttl_hours)
    if stale_removed:
        log.info("Cleaned up %d stale editor sessions (>%dh)", stale_removed, cfg.session_ttl_hours)

    if settings.CLEANUP_TMP_ON_STARTUP and cfg.tmp_dir.exists():
        for entry in cfg.tmp_dir.iterdir():
            try:
                if entry.is_dir():
                    shutil.rmtree(entry, ignore_errors=True)
                else:
                    entry.unlink(missing_ok=True)
            except OSError:
                pass

    await api.start()
    catalog = await outros.refresh()
    log.info("Loaded %d outro effects (%s)", len(catalog), cfg.outros_dir)

    app = BotApp(cfg, api, db, outros)

    try:
        me = await api.get_me()
        log.info("Logged in as @%s (id=%s)", me.get("username"), me.get("id"))
        await api.delete_webhook(drop_pending_updates=False)
        await api.set_my_commands(
            [
                {"command": "start", "description": "Главное меню"},
                {"command": "files", "description": "Мои файлы"},
                {"command": "settings", "description": "Настройки по умолчанию"},
                {"command": "help", "description": "Инструкция"},
            ]
        )
    except Exception:
        log.exception("Failed to initialize bot with Telegram API")
        await api.close()
        await db.close()
        raise

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    tasks: set[asyncio.Task[None]] = set()
    offset: int | None = None
    log.info("Long polling started (Bot API 10.5 Rich Messages).")

    try:
        while not stop_event.is_set():
            try:
                updates = await api.get_updates(offset=offset, timeout=settings.POLLING_TIMEOUT_SEC)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                log.warning("getUpdates error: %s — retrying in %.1fs", exc, settings.POLLING_RETRY_DELAY_SEC)
                await asyncio.sleep(settings.POLLING_RETRY_DELAY_SEC)
                continue

            for upd in updates:
                offset = int(upd["update_id"]) + 1
                t = asyncio.create_task(handle_update(app, upd))
                tasks.add(t)
                t.add_done_callback(tasks.discard)
    finally:
        log.info("Shutting down...")
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await api.close()
        await db.close()
        log.info("Shutdown complete.")


if __name__ == "__main__":
    asyncio.run(run_bot())
