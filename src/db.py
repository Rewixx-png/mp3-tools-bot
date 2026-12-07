"""
Async SQLite persistence for user defaults, uploaded files history,
and active editor sessions.
"""
from __future__ import annotations

import json
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiosqlite

import settings


def cleanup_session_temp_files(sid: str, state: dict[str, Any]) -> None:
    """Safely remove session-owned temporary uploads (`repaud_<sid>_*`, `cover_<sid>_*`)."""
    prefixes = (f"repaud_{sid}_", f"cover_{sid}_")
    for key in ("replace_audio_path", "cover_path"):
        raw = state.get(key)
        if not raw:
            continue
        p = Path(str(raw))
        if p.name.startswith(prefixes):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass


@dataclass
class UserSettings:
    user_id: int
    default_artist: str | None = None
    default_title: str | None = None
    default_cover_path: str | None = None
    default_cover_file_id: str | None = None


@dataclass
class MediaRecord:
    id: int
    user_id: int
    kind: str  # "audio" | "voice" | "video" | "video_note"
    local_path: str
    original_name: str
    tg_file_id: str
    duration: float
    size_bytes: int
    width: int
    height: int
    fps: float
    bitrate_kbps: int
    codec: str
    artist: str | None
    title: str | None
    cover_path: str | None
    has_audio: bool
    created_at: float


@dataclass
class EditorSession:
    sid: str
    user_id: int
    chat_id: int
    message_id: int
    file_id: int
    editor_type: str  # "video" | "audio"
    state: dict[str, Any]
    view: str
    pending_input: str | None
    preview_file_id: str | None
    preview_sig: str | None
    updated_at: float


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS user_settings (
    user_id INTEGER PRIMARY KEY,
    default_artist TEXT,
    default_title TEXT,
    default_cover_path TEXT,
    default_cover_file_id TEXT,
    pending_action TEXT,
    menu_chat_id INTEGER,
    menu_message_id INTEGER
);

CREATE TABLE IF NOT EXISTS media_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    local_path TEXT NOT NULL,
    original_name TEXT NOT NULL,
    tg_file_id TEXT NOT NULL,
    duration REAL NOT NULL DEFAULT 0,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    width INTEGER NOT NULL DEFAULT 0,
    height INTEGER NOT NULL DEFAULT 0,
    fps REAL NOT NULL DEFAULT 0,
    bitrate_kbps INTEGER NOT NULL DEFAULT 0,
    codec TEXT NOT NULL DEFAULT '',
    artist TEXT,
    title TEXT,
    cover_path TEXT,
    has_audio INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_media_files_user ON media_files(user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS editor_sessions (
    sid TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    chat_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    file_id INTEGER NOT NULL,
    editor_type TEXT NOT NULL,
    state_json TEXT NOT NULL,
    view TEXT NOT NULL DEFAULT 'main',
    pending_input TEXT,
    preview_file_id TEXT,
    preview_sig TEXT,
    updated_at REAL NOT NULL,
    FOREIGN KEY(file_id) REFERENCES media_files(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_sessions_user ON editor_sessions(user_id, updated_at DESC);
"""


class Database:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._conn: aiosqlite.Connection | None = None

    async def start(self) -> None:
        self._conn = await aiosqlite.connect(self.db_path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL;")
        await self._conn.execute("PRAGMA foreign_keys=ON;")
        await self._conn.executescript(SCHEMA_SQL)
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if not self._conn:
            raise RuntimeError("Database not initialized")
        return self._conn

    # ── User Settings & Menu Pending State ────────────────────────────────────

    async def _ensure_user(self, user_id: int) -> None:
        await self.conn.execute(
            "INSERT OR IGNORE INTO user_settings (user_id) VALUES (?)",
            (user_id,),
        )

    async def get_user_settings(self, user_id: int) -> UserSettings:
        await self._ensure_user(user_id)
        async with self.conn.execute(
            "SELECT user_id, default_artist, default_title, default_cover_path, default_cover_file_id "
            "FROM user_settings WHERE user_id = ?",
            (user_id,),
        ) as cur:
            row = await cur.fetchone()
        return UserSettings(
            user_id=row["user_id"],
            default_artist=row["default_artist"],
            default_title=row["default_title"],
            default_cover_path=row["default_cover_path"],
            default_cover_file_id=row["default_cover_file_id"],
        )

    async def update_user_settings(
        self,
        user_id: int,
        *,
        default_artist: Any = ...,
        default_title: Any = ...,
        default_cover_path: Any = ...,
        default_cover_file_id: Any = ...,
    ) -> UserSettings:
        await self._ensure_user(user_id)
        sets: list[str] = []
        vals: list[Any] = []
        if default_artist is not ...:
            sets.append("default_artist = ?")
            vals.append(default_artist)
        if default_title is not ...:
            sets.append("default_title = ?")
            vals.append(default_title)
        if default_cover_path is not ...:
            sets.append("default_cover_path = ?")
            vals.append(default_cover_path)
        if default_cover_file_id is not ...:
            sets.append("default_cover_file_id = ?")
            vals.append(default_cover_file_id)
        if sets:
            vals.append(user_id)
            await self.conn.execute(
                f"UPDATE user_settings SET {', '.join(sets)} WHERE user_id = ?",
                vals,
            )
            await self.conn.commit()
        return await self.get_user_settings(user_id)

    async def set_menu_pending(
        self,
        user_id: int,
        action: str | None,
        chat_id: int | None = None,
        message_id: int | None = None,
    ) -> None:
        await self._ensure_user(user_id)
        await self.conn.execute(
            "UPDATE user_settings SET pending_action = ?, menu_chat_id = ?, menu_message_id = ? "
            "WHERE user_id = ?",
            (action, chat_id, message_id, user_id),
        )
        await self.conn.commit()

    async def get_menu_pending(self, user_id: int) -> tuple[str | None, int | None, int | None]:
        await self._ensure_user(user_id)
        async with self.conn.execute(
            "SELECT pending_action, menu_chat_id, menu_message_id FROM user_settings WHERE user_id = ?",
            (user_id,),
        ) as cur:
            row = await cur.fetchone()
        return row["pending_action"], row["menu_chat_id"], row["menu_message_id"]

    # ── Media Files ───────────────────────────────────────────────────────────

    async def add_media_file(
        self,
        *,
        user_id: int,
        kind: str,
        local_path: str,
        original_name: str,
        tg_file_id: str,
        duration: float,
        size_bytes: int,
        width: int = 0,
        height: int = 0,
        fps: float = 0.0,
        bitrate_kbps: int = 0,
        codec: str = "",
        artist: str | None = None,
        title: str | None = None,
        cover_path: str | None = None,
        has_audio: bool = True,
        max_per_user: int = 30,
    ) -> MediaRecord:
        now = time.time()
        cur = await self.conn.execute(
            """
            INSERT INTO media_files (
                user_id, kind, local_path, original_name, tg_file_id,
                duration, size_bytes, width, height, fps, bitrate_kbps, codec,
                artist, title, cover_path, has_audio, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id, kind, local_path, original_name, tg_file_id,
                duration, size_bytes, width, height, fps, bitrate_kbps, codec,
                artist, title, cover_path, 1 if has_audio else 0, now,
            ),
        )
        new_id = cur.lastrowid
        await self.conn.commit()
        await self._prune_user_files(user_id, max_per_user)
        rec = await self.get_media_file(int(new_id))
        assert rec is not None
        return rec

    async def _prune_user_files(self, user_id: int, max_per_user: int) -> None:
        async with self.conn.execute(
            "SELECT id, local_path, cover_path FROM media_files "
            "WHERE user_id = ? ORDER BY created_at DESC LIMIT -1 OFFSET ?",
            (user_id, max_per_user),
        ) as cur:
            rows = await cur.fetchall()
        for r in rows:
            async with self.conn.execute(
                "SELECT sid, state_json FROM editor_sessions WHERE file_id = ?", (r["id"],)
            ) as scur:
                for srow in await scur.fetchall():
                    try:
                        cleanup_session_temp_files(srow["sid"], json.loads(srow["state_json"]))
                    except Exception:
                        pass
            for p_raw in (r["local_path"], r["cover_path"]):
                if p_raw:
                    try:
                        p = Path(p_raw)
                        if p.exists():
                            p.unlink()
                    except OSError:
                        pass
            await self.conn.execute("DELETE FROM media_files WHERE id = ?", (r["id"],))
        if rows:
            await self.conn.commit()

    @staticmethod
    def _row_to_media(row: aiosqlite.Row) -> MediaRecord:
        return MediaRecord(
            id=row["id"],
            user_id=row["user_id"],
            kind=row["kind"],
            local_path=row["local_path"],
            original_name=row["original_name"],
            tg_file_id=row["tg_file_id"],
            duration=row["duration"],
            size_bytes=row["size_bytes"],
            width=row["width"],
            height=row["height"],
            fps=row["fps"],
            bitrate_kbps=row["bitrate_kbps"],
            codec=row["codec"],
            artist=row["artist"],
            title=row["title"],
            cover_path=row["cover_path"],
            has_audio=bool(row["has_audio"]),
            created_at=row["created_at"],
        )

    async def get_media_file(self, file_id: int) -> MediaRecord | None:
        async with self.conn.execute("SELECT * FROM media_files WHERE id = ?", (file_id,)) as cur:
            row = await cur.fetchone()
        return self._row_to_media(row) if row else None

    async def list_user_files(
        self, user_id: int, *, offset: int = 0, limit: int = settings.FILES_PAGE_SIZE
    ) -> tuple[list[MediaRecord], int]:
        async with self.conn.execute(
            "SELECT COUNT(*) AS cnt FROM media_files WHERE user_id = ?", (user_id,)
        ) as cur:
            total = int((await cur.fetchone())["cnt"])
        async with self.conn.execute(
            "SELECT * FROM media_files WHERE user_id = ? ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (user_id, limit, offset),
        ) as cur:
            rows = await cur.fetchall()
        return [self._row_to_media(r) for r in rows], total

    # ── Editor Sessions ───────────────────────────────────────────────────────

    async def create_session(
        self,
        *,
        user_id: int,
        chat_id: int,
        message_id: int,
        file_id: int,
        editor_type: str,
        state: dict[str, Any],
        preview_file_id: str | None = None,
        preview_sig: str | None = None,
    ) -> EditorSession:
        sid = secrets.token_hex(3)  # 6 hex chars (compact for callback_data <= 64 bytes)
        now = time.time()
        await self.conn.execute(
            """
            INSERT INTO editor_sessions (
                sid, user_id, chat_id, message_id, file_id, editor_type,
                state_json, view, pending_input, preview_file_id, preview_sig, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'main', NULL, ?, ?, ?)
            """,
            (
                sid, user_id, chat_id, message_id, file_id, editor_type,
                json.dumps(state, ensure_ascii=False), preview_file_id, preview_sig, now,
            ),
        )
        await self.conn.commit()
        sess = await self.get_session(sid)
        assert sess is not None
        return sess

    @staticmethod
    def _row_to_session(row: aiosqlite.Row) -> EditorSession:
        return EditorSession(
            sid=row["sid"],
            user_id=row["user_id"],
            chat_id=row["chat_id"],
            message_id=row["message_id"],
            file_id=row["file_id"],
            editor_type=row["editor_type"],
            state=json.loads(row["state_json"]),
            view=row["view"],
            pending_input=row["pending_input"],
            preview_file_id=row["preview_file_id"],
            preview_sig=row["preview_sig"],
            updated_at=row["updated_at"],
        )

    async def get_session(self, sid: str) -> EditorSession | None:
        async with self.conn.execute("SELECT * FROM editor_sessions WHERE sid = ?", (sid,)) as cur:
            row = await cur.fetchone()
        return self._row_to_session(row) if row else None

    async def get_pending_session(self, user_id: int) -> EditorSession | None:
        async with self.conn.execute(
            "SELECT * FROM editor_sessions WHERE user_id = ? AND pending_input IS NOT NULL "
            "ORDER BY updated_at DESC LIMIT 1",
            (user_id,),
        ) as cur:
            row = await cur.fetchone()
        return self._row_to_session(row) if row else None

    async def clear_user_pending_inputs(self, user_id: int) -> None:
        await self.conn.execute(
            "UPDATE editor_sessions SET pending_input = NULL WHERE user_id = ? AND pending_input IS NOT NULL",
            (user_id,),
        )
        await self.conn.execute(
            "UPDATE user_settings SET pending_action = NULL WHERE user_id = ?",
            (user_id,),
        )
        await self.conn.commit()

    async def save_session(self, sess: EditorSession) -> None:
        sess.updated_at = time.time()
        await self.conn.execute(
            """
            UPDATE editor_sessions
            SET message_id = ?, state_json = ?, view = ?, pending_input = ?,
                preview_file_id = ?, preview_sig = ?, updated_at = ?
            WHERE sid = ?
            """,
            (
                sess.message_id,
                json.dumps(sess.state, ensure_ascii=False),
                sess.view,
                sess.pending_input,
                sess.preview_file_id,
                sess.preview_sig,
                sess.updated_at,
                sess.sid,
            ),
        )
        await self.conn.commit()

    async def delete_session(self, sid: str) -> None:
        sess = await self.get_session(sid)
        if sess is not None:
            cleanup_session_temp_files(sess.sid, sess.state)
        await self.conn.execute("DELETE FROM editor_sessions WHERE sid = ?", (sid,))
        await self.conn.commit()

    async def cleanup_stale_sessions(self, ttl_hours: int = settings.DEFAULT_SESSION_TTL_HOURS) -> int:
        cutoff = time.time() - max(1, int(ttl_hours)) * 3600.0
        async with self.conn.execute(
            "SELECT sid, state_json FROM editor_sessions WHERE updated_at < ?", (cutoff,)
        ) as cur:
            rows = await cur.fetchall()
        for r in rows:
            try:
                cleanup_session_temp_files(r["sid"], json.loads(r["state_json"]))
            except Exception:
                pass
        if rows:
            await self.conn.execute("DELETE FROM editor_sessions WHERE updated_at < ?", (cutoff,))
            await self.conn.commit()
        return len(rows)
