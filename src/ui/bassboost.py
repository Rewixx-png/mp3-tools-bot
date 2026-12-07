"""
Shared Rich Message UI builders for the detailed Bassboost Studio submenu
(used identically by both Audio Editor and Video Editor).
"""
from __future__ import annotations

from typing import Any

from ..db import EditorSession
from ..media.filters import (
    BASSBOOST_DRIVE_LABELS,
    BASSBOOST_FREQ_PRESETS,
    BASSBOOST_PRESETS,
    BASSBOOST_STYLES,
    BASSBOOST_STYLE_MAP,
    BASSBOOST_WIDTH_LABELS,
    get_bassboost_config,
)
from ..rich import (
    btn,
    button_row,
    code,
    heading,
    kv_table,
    paragraph,
    rich_message,
    toggle_btn,
)


def build_bassboost_submenu(sess: EditorSession, prefix: str) -> dict[str, Any]:
    """Build main Bassboost Studio card with styles, strength presets, and fine DSP knobs."""
    sid = sess.sid
    cfg = get_bassboost_config(sess.state)
    spec = BASSBOOST_STYLE_MAP.get(cfg.style, BASSBOOST_STYLES[0])
    is_on = cfg.level > 0

    blocks: list[dict[str, Any]] = [heading("💥 Bassboost", size=3)]

    if is_on:
        blocks.append(
            kv_table(
                [
                    ("Стиль", f"{spec.btn_label} · {cfg.level}%"),
                    ("Частота / Ширина", f"{cfg.freq} Гц · {BASSBOOST_WIDTH_LABELS[cfg.width]}"),
                    ("Перегруз", BASSBOOST_DRIVE_LABELS[cfg.drive]),
                    (
                        "Защита / Верха",
                        f"Лимитер {'вкл' if cfg.limiter else 'выкл'} · Срез {'вкл' if cfg.cut_highs else 'выкл'}",
                    ),
                ]
            )
        )
        blocks.append(
            paragraph(
                [
                    f"{spec.description}.\nИли пришлите силу (",
                    code("100–1000"),
                    ") / частоту (",
                    code("60hz"),
                    "), например ",
                    code("450 60hz"),
                    ".",
                ]
            )
        )
    else:
        blocks.append(kv_table([("Статус", "выкл")]))
        blocks.append(
            paragraph(
                [
                    "Выберите стиль и силу усиления или пришлите число ",
                    code("100–1000"),
                    " (например ",
                    code("450 60hz"),
                    ").",
                ]
            )
        )

    # ── Стиль баса ────────────────────────────────────────────────────────────
    blocks.append(heading("Стиль баса", size=5))
    blocks.append(
        button_row(
            [
                toggle_btn(s.btn_label, f"{prefix}:{sid}:bb:st:{s.key}", active=(is_on and cfg.style == s.key))
                for s in BASSBOOST_STYLES[:3]
            ]
        )
    )
    blocks.append(
        button_row(
            [
                toggle_btn(s.btn_label, f"{prefix}:{sid}:bb:st:{s.key}", active=(is_on and cfg.style == s.key))
                for s in BASSBOOST_STYLES[3:]
            ]
        )
    )

    # ── Сила усиления ─────────────────────────────────────────────────────────
    levels = [(v, lbl) for v, lbl in BASSBOOST_PRESETS if v > 0]
    blocks.append(heading("Сила усиления", size=5))
    blocks.append(
        button_row(
            [toggle_btn(lbl, f"{prefix}:{sid}:bb:lv:{val}", active=(cfg.level == val)) for val, lbl in levels[:3]]
        )
    )
    blocks.append(
        button_row(
            [toggle_btn(lbl, f"{prefix}:{sid}:bb:lv:{val}", active=(cfg.level == val)) for val, lbl in levels[3:]]
        )
    )

    # ── Подробная настройка ───────────────────────────────────────────────────
    blocks.append(heading("Подробная настройка", size=5))
    blocks.append(
        button_row(
            [
                btn(f"🎛 Частота: {cfg.freq} Гц", f"{prefix}:{sid}:view:bb_freq"),
                btn(f"🔥 Перегруз: {BASSBOOST_DRIVE_LABELS[cfg.drive]}", f"{prefix}:{sid}:bb:drv"),
            ]
        )
    )
    blocks.append(
        button_row(
            [
                btn(f"📐 Ширина: {BASSBOOST_WIDTH_LABELS[cfg.width]}", f"{prefix}:{sid}:bb:wid"),
                btn(f"🛡 Лимитер: {'вкл' if cfg.limiter else 'выкл'}", f"{prefix}:{sid}:bb:lim"),
            ]
        )
    )
    blocks.append(
        button_row(
            [
                btn(f"🔇 Срез верхов: {'вкл' if cfg.cut_highs else 'выкл'}", f"{prefix}:{sid}:bb:cut"),
            ]
        )
    )

    if is_on:
        blocks.append(button_row([btn("✖️ Выключить Bassboost", f"{prefix}:{sid}:bb:off", style="danger")]))

    blocks.append(button_row([btn("⬅️ Назад", f"{prefix}:{sid}:back")]))
    return rich_message(blocks)


def build_bassboost_freq_submenu(sess: EditorSession, prefix: str) -> dict[str, Any]:
    """Frequency picker submenu (30–250 Hz) with presets and manual input."""
    sid = sess.sid
    cfg = get_bassboost_config(sess.state)
    blocks: list[dict[str, Any]] = [
        heading("🎛 Частота бассбуста", size=3),
        kv_table([("Сейчас", f"{cfg.freq} Гц")]),
        paragraph(
            [
                "Выберите частоту или пришлите число от ",
                code("30"),
                " до ",
                code("250"),
                " Гц.\nНиже (45–65 Гц) — глубокий сабвуфер, выше (100–180 Гц) — ударный панч и мидбас.",
            ]
        ),
    ]
    for i in range(0, len(BASSBOOST_FREQ_PRESETS), 2):
        pair = BASSBOOST_FREQ_PRESETS[i : i + 2]
        blocks.append(
            button_row(
                [toggle_btn(lbl, f"{prefix}:{sid}:bb:frq:{hz}", active=(cfg.freq == hz)) for hz, lbl in pair]
            )
        )
    blocks.append(button_row([btn("⬅️ Назад", f"{prefix}:{sid}:view:bassboost")]))
    return rich_message(blocks)
