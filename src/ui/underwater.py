"""
Shared Rich Message UI builders for the interactive Underwater Audio Studio:
  - Main Underwater view (depth presets + active interval + smooth dive-in / surface-out)
  - Trim-style interval picker (`uw_range`)
  - Dive-in / Surface-out duration pickers (`uw_fin`, `uw_fout`)
Used identically by both Video Editor (`v`) and Audio Editor (`a`).
"""
from __future__ import annotations

from typing import Any

from ..db import EditorSession
from ..media.filters import (
    DEFAULT_FADE_SEC,
    FADE_STEP_PRESETS,
    UNDERWATER_OPTIONS,
    UNDERWATER_SHORT_LABELS,
    format_fade_sec,
    get_underwater_config,
    underwater_segment_duration,
)
from ..media.probe import format_duration
from ..rich import btn, button_row, code, heading, kv_table, paragraph, rich_message, toggle_btn


def _format_uw_range(start: float | None, end: float | None, total_duration: float) -> str:
    if start is None and end is None:
        return "весь ролик"
    s = float(start or 0.0)
    e = float(end) if end is not None else max(0.5, total_duration)
    return f"{format_duration(s)}–{format_duration(e)}"


def build_underwater_submenu(
    sess: EditorSession,
    prefix: str,
    total_duration: float,
) -> dict[str, Any]:
    sid = sess.sid
    cfg = get_underwater_config(sess.state)
    is_on = cfg.mode != "none"
    dur = max(0.5, round(float(total_duration or 0.0), 2))
    seg_dur = underwater_segment_duration(cfg, dur)
    both_def = min(DEFAULT_FADE_SEC, max(0.2, round(seg_dur / 2.0, 1)))
    range_lbl = _format_uw_range(cfg.start, cfg.end, dur)

    blocks: list[dict[str, Any]] = [heading("🌊 Подводный эффект", size=3)]

    if is_on:
        blocks.append(
            kv_table(
                [
                    ("Режим", UNDERWATER_SHORT_LABELS.get(cfg.mode, cfg.mode)),
                    ("Участок", f"{range_lbl} ({format_fade_sec(seg_dur)})"),
                    ("🌅 Погружение", format_fade_sec(cfg.fade_in) if cfg.fade_in > 0 else "сразу"),
                    ("🌃 Выход", format_fade_sec(cfg.fade_out) if cfg.fade_out > 0 else "сразу"),
                ]
            )
        )
    else:
        blocks.append(kv_table([("Статус", "выкл")]))

    blocks.append(
        paragraph(
            [
                "Чистый подводный звук без грязи. Можно задать участок времени (как в обрезке) "
                "и плавное погружение/выход — по умолчанию ",
                code("2 с"),
                ". Можно прислать переходы вручную: ",
                code("2 3"),
                ", ",
                code("вход 4"),
                " или ",
                code("выход 5"),
                ".",
            ]
        )
    )

    if is_on and cfg.fade_in + cfg.fade_out > seg_dur + 1e-4:
        blocks.append(
            paragraph(
                f"⚠️ Сумма погружения и выхода ({format_fade_sec(cfg.fade_in + cfg.fade_out)}) больше длины участка "
                f"({format_fade_sec(seg_dur)}): при рендере они пропорционально сожмутся."
            )
        )

    # ── Глубина эффекта ───────────────────────────────────────────────────────
    blocks.append(heading("Глубина эффекта", size=5))
    blocks.append(
        button_row(
            [
                toggle_btn(p.label, f"{prefix}:{sid}:uw:m:{p.key}", active=(cfg.mode == p.key))
                for p in UNDERWATER_OPTIONS[:2]
            ]
        )
    )
    blocks.append(
        button_row(
            [
                toggle_btn(p.label, f"{prefix}:{sid}:uw:m:{p.key}", active=(cfg.mode == p.key))
                for p in UNDERWATER_OPTIONS[2:]
            ]
        )
    )

    # ── Участок действия (как обрезка) ────────────────────────────────────────
    blocks.append(heading("Участок действия", size=5))
    blocks.append(button_row([btn(f"⏱ Интервал: {range_lbl}", f"{prefix}:{sid}:view:uw_range")]))

    # ── Плавное погружение / выход ────────────────────────────────────────────
    blocks.append(heading("Плавное погружение и выход", size=5))
    in_lbl = f"🌅 Погружение ({format_fade_sec(cfg.fade_in)})" if cfg.fade_in > 0 else "🌅 Погружение (2 с)"
    out_lbl = f"🌃 Выход ({format_fade_sec(cfg.fade_out)})" if cfg.fade_out > 0 else "🌃 Выход (2 с)"
    blocks.append(
        button_row(
            [
                toggle_btn(in_lbl, f"{prefix}:{sid}:uw:tin", active=(cfg.fade_in > 0)),
                toggle_btn(out_lbl, f"{prefix}:{sid}:uw:tout", active=(cfg.fade_out > 0)),
            ]
        )
    )
    quick_row = [btn(f"🌓 Оба по {format_fade_sec(both_def)}", f"{prefix}:{sid}:uw:both")]
    if cfg.fade_in > 0 or cfg.fade_out > 0:
        quick_row.append(btn("✖️ Без плавности", f"{prefix}:{sid}:uw:foff", style="danger"))
    blocks.append(button_row(quick_row))
    blocks.append(
        button_row(
            [
                btn(f"⏱ Вход: {format_fade_sec(cfg.fade_in)}", f"{prefix}:{sid}:view:uw_fin"),
                btn(f"⏱ Выход: {format_fade_sec(cfg.fade_out)}", f"{prefix}:{sid}:view:uw_fout"),
            ]
        )
    )

    blocks.append(button_row([btn("⬅️ Назад", f"{prefix}:{sid}:back")]))
    return rich_message(blocks)


def build_underwater_range_submenu(
    sess: EditorSession,
    prefix: str,
    total_duration: float,
) -> dict[str, Any]:
    """Trim-style time interval selector for when the underwater effect is active."""
    sid = sess.sid
    cfg = get_underwater_config(sess.state)
    dur = max(0.5, round(float(total_duration or 0.0), 2))
    range_lbl = _format_uw_range(cfg.start, cfg.end, dur)

    blocks: list[dict[str, Any]] = [
        heading("⏱ Участок подводного эффекта", size=3),
        kv_table(
            [
                ("Длительность", f"{format_duration(dur)} ({format_fade_sec(dur)})"),
                ("Сейчас", range_lbl),
            ]
        ),
        paragraph(
            [
                "Пришлите интервал, когда должен звучать подводный эффект, например ",
                code("0:05-0:15"),
                ", ",
                code("5-"),
                " (с 5 с до конца) или ",
                code("-10"),
                " (первые 10 с).",
            ]
        ),
        button_row(
            [
                btn("Первые 5 с", f"{prefix}:{sid}:uw:r:f5"),
                btn("Первые 10 с", f"{prefix}:{sid}:uw:r:f10"),
                btn("Первые 15 с", f"{prefix}:{sid}:uw:r:f15"),
            ]
        ),
        button_row(
            [
                btn("С 5 с до конца", f"{prefix}:{sid}:uw:r:a5"),
                btn("Последние 10 с", f"{prefix}:{sid}:uw:r:l10"),
            ]
        ),
    ]
    if cfg.start is not None or cfg.end is not None:
        blocks.append(button_row([btn("♻️ Сбросить (весь ролик)", f"{prefix}:{sid}:uw:r:reset")]))
    blocks.append(button_row([btn("⬅️ Назад", f"{prefix}:{sid}:view:underwater")]))
    return rich_message(blocks)


def build_underwater_fade_side_submenu(
    sess: EditorSession,
    prefix: str,
    total_duration: float,
    side: str,
) -> dict[str, Any]:
    """Duration picker for smooth dive-in (`in`) or surface-out (`out`) of the underwater effect."""
    sid = sess.sid
    cfg = get_underwater_config(sess.state)
    seg_dur = underwater_segment_duration(cfg, total_duration)
    cur = cfg.fade_in if side == "in" else cfg.fade_out
    other = cfg.fade_out if side == "in" else cfg.fade_in
    max_avail = max(0.0, round(seg_dur - other, 1))
    title = "🌅 Плавное погружение (вход)" if side == "in" else "🌃 Плавный выход из воды"

    blocks: list[dict[str, Any]] = [
        heading(title, size=3),
        kv_table(
            [
                ("⏱ Длина участка", format_fade_sec(seg_dur)),
                ("📏 Доступно макс.", format_fade_sec(max_avail)),
                ("Сейчас", format_fade_sec(cur) if cur > 0 else "сразу"),
            ]
        ),
    ]

    if max_avail < 0.2:
        half = format_fade_sec(round(seg_dur / 2.0, 1))
        other_name = "выход" if side == "in" else "погружение"
        blocks.append(
            paragraph(
                f"Свободного времени нет — {other_name} уже занимает весь участок. "
                f"Сначала уменьшите {other_name} (например, до {half}) или отключите его."
            )
        )
        if cur > 0:
            blocks.append(button_row([btn("✖️ Без плавности", f"{prefix}:{sid}:uw:s:{side}:0", style="danger")]))
    else:
        blocks.append(
            paragraph(
                [
                    "Выберите длительность перехода или пришлите число в секундах (от ",
                    code("0.2"),
                    " до ",
                    code(f"{max_avail:g}"),
                    ", ",
                    code("0"),
                    " — сразу).",
                ]
            )
        )
        opts: list[tuple[float, str]] = [(0.0, "сразу")]
        for sec in FADE_STEP_PRESETS:
            if sec <= max_avail + 1e-4:
                opts.append((sec, format_fade_sec(sec)))
        if max_avail >= 0.5 and all(abs(max_avail - v) > 0.05 for v, _ in opts):
            opts.append((max_avail, f"Макс ({format_fade_sec(max_avail)})"))
        for i in range(0, len(opts), 3):
            chunk = opts[i : i + 3]
            blocks.append(
                button_row(
                    [
                        toggle_btn(lbl, f"{prefix}:{sid}:uw:s:{side}:{val:g}", active=(abs(cur - val) < 0.05))
                        for val, lbl in chunk
                    ]
                )
            )

    blocks.append(button_row([btn("⬅️ Назад", f"{prefix}:{sid}:view:underwater")]))
    return rich_message(blocks)
