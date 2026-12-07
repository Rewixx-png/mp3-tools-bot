"""
Shared Rich Message UI builder for the Underwater Audio Effect submenu
(used by both Video Editor and Audio Editor).
"""
from __future__ import annotations

from typing import Any

from ..db import EditorSession
from ..media.filters import UNDERWATER_OPTIONS
from ..rich import btn, button_row, heading, paragraph, rich_message, toggle_btn


def build_underwater_submenu(sess: EditorSession, prefix: str) -> dict[str, Any]:
    sid = sess.sid
    cur = str(sess.state.get("underwater", "none"))
    return rich_message(
        [
            heading("🌊 Подводный эффект", size=3),
            paragraph(
                "Чистый эффект звучания под водой — мягко приглушает верха, "
                "добавляет тёплую глубину и деликатный объём без грязи и хрипа."
            ),
            button_row(
                [
                    toggle_btn(p.label, f"{prefix}:{sid}:uw:{p.key}", active=(cur == p.key))
                    for p in UNDERWATER_OPTIONS[:2]
                ]
            ),
            button_row(
                [
                    toggle_btn(p.label, f"{prefix}:{sid}:uw:{p.key}", active=(cur == p.key))
                    for p in UNDERWATER_OPTIONS[2:]
                ]
            ),
            button_row([btn("⬅️ Назад", f"{prefix}:{sid}:back")]),
        ]
    )
