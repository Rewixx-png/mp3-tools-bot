"""
Rich Message UI builders for Video Editor and all its submenus:
  - Main editor (adaptive for Кружок / Видео / GIF / Голосовое / MP3)
  - ✂️ Обрезка
  - ⏩ Скорость
  - 🎨 Фильтр
  - ✨ Эффект в конце (paginated)
  - 🔊 Звук
  - 💥 Bassboost
  - 🎯 Кадр
  - ⬜ Фон
"""
from __future__ import annotations

import hashlib
import json
from math import ceil
from typing import Any

from ..db import EditorSession, MediaRecord
from ..media.filters import (
    BASSBOOST_PRESETS,
    CIRCLE_ALIGN_LABELS,
    CIRCLE_BG_LABELS,
    CIRCLE_FIT_LABELS,
    SPEED_OPTIONS,
    VIDEO_FILTERS,
    VIDEO_FILTER_MAP,
    VIDEO_SOUND_LABELS,
    VIDEO_STRETCH_ASPECT_PRESETS,
    VIDEO_STRETCH_MULT_PRESETS,
    VIDEO_STRETCH_PRESET_KEYS,
    format_bassboost,
    format_speed_btn,
    format_video_stretch,
)
from ..media.outros import OutroManager
from ..media.probe import format_duration, format_size
from ..media.processor import estimate_effective_duration
from ..rich import (
    btn,
    button_row,
    close_row,
    code,
    disabled_btn,
    heading,
    kv_table,
    paragraph,
    photo_block,
    rich_message,
    toggle_btn,
)


def default_video_state(kind: str) -> dict[str, Any]:
    return {
        "format": "video" if kind == "video_note" else "circle",
        "trim_start": None,
        "trim_end": None,
        "speed": 1.0,
        "speed_pitch": False,
        "vfilter": "none",
        "outro": "none",
        "rotation": 0,
        "mirror": False,
        "sound_mode": "original",
        "replace_audio_path": None,
        "bassboost": 0,
        "circle_fit": "crop",
        "circle_align": "center",
        "circle_bg": "original",
        "video_stretch": "none",
        "has_spoiler": False,
    }


def video_preview_signature(state: dict[str, Any]) -> str | None:
    fmt = state.get("format", "circle")
    if fmt not in ("circle", "video", "gif"):
        return None
    key = {
        "fmt": "circle" if fmt == "circle" else "rect",
        "rot": int(state.get("rotation", 0)),
        "mir": bool(state.get("mirror", False)),
        "flt": str(state.get("vfilter", "none")),
        "ts": round(float(state.get("trim_start") or 0.0), 1),
    }
    if fmt == "circle":
        key["cfit"] = state.get("circle_fit", "crop")
        key["cal"] = state.get("circle_align", "center")
        key["cbg"] = state.get("circle_bg", "original")
    else:
        key["vstr"] = str(state.get("video_stretch", "none"))
    return hashlib.md5(json.dumps(key, sort_keys=True).encode()).hexdigest()[:12]


def _format_trim_label(state: dict[str, Any]) -> str:
    ts = state.get("trim_start")
    te = state.get("trim_end")
    if ts is None and te is None:
        return "весь ролик"
    return f"{format_duration(float(ts or 0))}–{format_duration(float(te or 0))}"


def render_video_editor_view(
    sess: EditorSession,
    rec: MediaRecord,
    outros: OutroManager,
    *,
    photo_media: str | None = None,
) -> dict[str, Any]:
    view = sess.view or "main"
    if view == "trim":
        return _build_trim_submenu(sess, rec)
    if view == "speed":
        return _build_speed_submenu(sess)
    if view == "filter":
        return _build_filter_submenu(sess)
    if view.startswith("outro:"):
        page = int(view.split(":", 1)[1])
        return _build_outro_submenu(sess, outros, page)
    if view == "sound":
        return _build_sound_submenu(sess)
    if view == "sound_wait":
        return _build_sound_wait_submenu(sess)
    if view == "bassboost":
        return _build_bassboost_submenu(sess)
    if view == "circle_align":
        return _build_circle_align_submenu(sess)
    if view == "circle_bg":
        return _build_circle_bg_submenu(sess)
    if view == "stretch":
        return _build_stretch_submenu(sess)
    return _build_main_video_view(sess, rec, outros, photo_media=photo_media)


def _build_main_video_view(
    sess: EditorSession,
    rec: MediaRecord,
    outros: OutroManager,
    *,
    photo_media: str | None,
) -> dict[str, Any]:
    sid = sess.sid
    st = sess.state
    fmt = st.get("format", "circle")
    is_visual = fmt in ("circle", "video", "gif")

    blocks: list[dict[str, Any]] = [close_row(f"v:{sid}:close")]

    if is_visual and photo_media:
        blocks.append(photo_block(photo_media))

    blocks.append(heading("🎬 Видеоредактор", size=3))

    fps_str = f" · {int(round(rec.fps))} fps" if rec.fps > 0 else ""
    src_str = f"{rec.width} × {rec.height}{fps_str}" if rec.width and rec.height else "видео"
    blocks.append(
        kv_table(
            [
                ("🎞 Исходник", src_str),
                ("⏱ Длительность", format_duration(rec.duration)),
                ("📁 Размер", format_size(rec.size_bytes)),
            ]
        )
    )

    # ── Формат ────────────────────────────────────────────────────────────────
    blocks.append(heading("Формат", size=5))
    blocks.append(
        button_row(
            [
                toggle_btn("⭕ Кружок", f"v:{sid}:fmt:circle", active=(fmt == "circle")),
                toggle_btn("🎬 Видео", f"v:{sid}:fmt:video", active=(fmt == "video")),
                toggle_btn("🎞 GIF", f"v:{sid}:fmt:gif", active=(fmt == "gif")),
            ]
        )
    )
    blocks.append(
        button_row(
            [
                toggle_btn("🎤 Голосовое", f"v:{sid}:fmt:voice", active=(fmt == "voice")),
                toggle_btn("🎵 MP3", f"v:{sid}:fmt:mp3", active=(fmt == "mp3")),
            ]
        )
    )

    # ── Монтаж ────────────────────────────────────────────────────────────────
    blocks.append(heading("Монтаж", size=5))
    blocks.append(
        button_row(
            [
                btn(f"✂️ Обрезка: {_format_trim_label(st)}", f"v:{sid}:view:trim"),
                btn(
                    f"⏩ Скорость: {format_speed_btn(float(st.get('speed', 1.0)), bool(st.get('speed_pitch', False)))}",
                    f"v:{sid}:view:speed",
                ),
            ]
        )
    )

    if is_visual:
        flt_label = VIDEO_FILTER_MAP.get(st.get("vfilter", "none"), VIDEO_FILTERS[0]).label
        outro_label = outros.label(st.get("outro"))
        if len(outro_label) > 14:
            outro_label = outro_label[:13] + "…"
        rot = int(st.get("rotation", 0)) % 360
        mir_label = "вкл" if st.get("mirror") else "выкл"
        blocks.append(
            button_row(
                [
                    btn(f"🎨 Фильтр: {flt_label}", f"v:{sid}:view:filter"),
                    btn(f"✨ Эффект: {outro_label}", f"v:{sid}:view:outro:0"),
                ]
            )
        )
        blocks.append(
            button_row(
                [
                    btn(f"🔄 Поворот: {rot}°", f"v:{sid}:rot"),
                    btn(f"🪞 Зеркало: {mir_label}", f"v:{sid}:mir"),
                ]
            )
        )

    # ── Звук (все форматы кроме GIF) ──────────────────────────────────────────
    if fmt != "gif":
        blocks.append(heading("Звук", size=5))
        snd_label = VIDEO_SOUND_LABELS.get(st.get("sound_mode", "original"), "Оригинал")
        bb_label = format_bassboost(int(st.get("bassboost", 0)))
        blocks.append(
            button_row(
                [
                    btn(f"🔊 Звук: {snd_label}", f"v:{sid}:view:sound"),
                    btn(f"💥 Bassboost: {bb_label}", f"v:{sid}:view:bassboost"),
                ]
            )
        )

    # ── Формат-специфичная секция ─────────────────────────────────────────────
    eff_dur = estimate_effective_duration(rec.duration, st, is_audio=False)
    outro_spec = outros.get(st.get("outro")) if is_visual else None
    total_dur = eff_dur + (outro_spec.duration if outro_spec else 0.0)

    if fmt == "circle":
        if total_dur > 60.5:
            blocks.append(
                paragraph(
                    "⚠️ Кружок: максимум 60 с, будет использован фрагмент 0:00–1:00. "
                    "Выберите другой интервал в «Обрезке»."
                )
            )
        cfit = st.get("circle_fit", "crop")
        cal = CIRCLE_ALIGN_LABELS.get(st.get("circle_align", "center"), "Центр")
        cbg = CIRCLE_BG_LABELS.get(st.get("circle_bg", "original"), "оригинал")
        blocks.append(heading("Кружок", size=5))
        blocks.append(
            button_row(
                [
                    toggle_btn("✂️ Обрезать", f"v:{sid}:cfit:crop", active=(cfit == "crop")),
                    toggle_btn("🔲 Вписать", f"v:{sid}:cfit:fit", active=(cfit == "fit")),
                    toggle_btn("↔️ Растянуть", f"v:{sid}:cfit:stretch", active=(cfit == "stretch")),
                ]
            )
        )
        blocks.append(
            button_row(
                [
                    btn(f"🎯 Кадр: {cal}", f"v:{sid}:view:circle_align"),
                    btn(f"⬜ Фон: {cbg}", f"v:{sid}:view:circle_bg"),
                ]
            )
        )
        blocks.append(button_row([btn("👁 Превью", f"v:{sid}:prev")]))
        blocks.append(button_row([btn("✅ Создать: ⭕ Кружок", f"v:{sid}:go", style="success")]))

    elif fmt == "video":
        vstr_lbl = format_video_stretch(st.get("video_stretch"))
        sp_lbl = "да" if st.get("has_spoiler") else "нет"
        blocks.append(heading("Видео", size=5))
        blocks.append(button_row([btn(f"↔️ Растяжение: {vstr_lbl}", f"v:{sid}:view:stretch")]))
        blocks.append(button_row([btn(f"🙈 Под спойлером: {sp_lbl}", f"v:{sid}:spoil")]))
        blocks.append(button_row([btn("👁 Превью", f"v:{sid}:prev")]))
        blocks.append(button_row([btn("✅ Создать: 🎬 Видео", f"v:{sid}:go", style="success")]))

    elif fmt == "gif":
        if total_dur > 30.5:
            blocks.append(
                paragraph(
                    "⚠️ GIF: максимум 30 с, будет использован фрагмент 0:00–0:30. "
                    "Выберите другой интервал в «Обрезке»."
                )
            )
        vstr_lbl = format_video_stretch(st.get("video_stretch"))
        blocks.append(heading("GIF", size=5))
        blocks.append(button_row([btn(f"↔️ Растяжение: {vstr_lbl}", f"v:{sid}:view:stretch")]))
        blocks.append(button_row([btn("👁 Превью", f"v:{sid}:prev")]))
        blocks.append(button_row([btn("✅ Создать: 🎞 GIF", f"v:{sid}:go", style="success")]))

    elif fmt == "voice":
        blocks.append(button_row([btn("✅ Создать: 🎤 Голосовое", f"v:{sid}:go", style="success")]))

    else:  # mp3
        blocks.append(button_row([btn("✅ Создать: 🎵 MP3", f"v:{sid}:go", style="success")]))

    return rich_message(blocks)


# ── Submenus ──────────────────────────────────────────────────────────────────

def _build_trim_submenu(sess: EditorSession, rec: MediaRecord) -> dict[str, Any]:
    sid = sess.sid
    st = sess.state
    blocks: list[dict[str, Any]] = [
        heading("✂️ Обрезка", size=3),
        kv_table(
            [
                ("Длительность", format_duration(rec.duration)),
                ("Сейчас", _format_trim_label(st)),
            ]
        ),
        paragraph(["Пришлите интервал, например ", code("0:05-0:20")]),
        button_row(
            [
                btn("Первые 15 с", f"v:{sid}:trim:f15"),
                btn("Первые 30 с", f"v:{sid}:trim:f30"),
                btn("Последние 15 с", f"v:{sid}:trim:l15"),
            ]
        ),
        button_row([btn("Последние 30 с", f"v:{sid}:trim:l30")]),
    ]
    if st.get("trim_start") is not None or st.get("trim_end") is not None:
        blocks.append(button_row([btn("♻️ Сбросить (весь ролик)", f"v:{sid}:trim:reset")]))
    blocks.append(button_row([btn("⬅️ Назад", f"v:{sid}:back")]))
    return rich_message(blocks)


def _build_speed_submenu(sess: EditorSession) -> dict[str, Any]:
    sid = sess.sid
    cur = float(sess.state.get("speed", 1.0))
    pitch_on = bool(sess.state.get("speed_pitch", False))
    row1 = [toggle_btn(lbl, f"v:{sid}:spd:{val:g}", active=abs(cur - val) < 1e-4) for val, lbl in SPEED_OPTIONS[:3]]
    row2 = [toggle_btn(lbl, f"v:{sid}:spd:{val:g}", active=abs(cur - val) < 1e-4) for val, lbl in SPEED_OPTIONS[3:]]
    pitch_lbl = "🎙 Менять голос (тон): вкл" if pitch_on else "🎙 Менять голос (тон): выкл"
    return rich_message(
        [
            heading("⏩ Скорость", size=3),
            paragraph("Если включить изменение голоса: при ускорении он станет выше (писклявым), при замедлении — ниже (грубым)."),
            button_row(row1),
            button_row(row2),
            button_row([toggle_btn(pitch_lbl, f"v:{sid}:spitch", active=pitch_on)]),
            button_row([btn("⬅️ Назад", f"v:{sid}:back")]),
        ]
    )


def _build_filter_submenu(sess: EditorSession) -> dict[str, Any]:
    sid = sess.sid
    cur = str(sess.state.get("vfilter", "none"))
    blocks: list[dict[str, Any]] = [heading("🎨 Фильтр", size=3)]
    for i in range(0, len(VIDEO_FILTERS), 2):
        pair = VIDEO_FILTERS[i : i + 2]
        blocks.append(
            button_row(
                [toggle_btn(p.label, f"v:{sid}:flt:{p.key}", active=(cur == p.key)) for p in pair]
            )
        )
    blocks.append(button_row([btn("⬅️ Назад", f"v:{sid}:back")]))
    return rich_message(blocks)


def _build_outro_submenu(sess: EditorSession, outros: OutroManager, page: int) -> dict[str, Any]:
    sid = sess.sid
    cur = str(sess.state.get("outro", "none"))
    items = outros.catalog
    per_page = 8
    total_pages = max(1, ceil(len(items) / per_page))
    page = max(0, min(page, total_pages - 1))
    chunk = items[page * per_page : (page + 1) * per_page]

    blocks: list[dict[str, Any]] = [heading("✨ Эффект в конце", size=3)]
    if cur != "none":
        blocks.append(button_row([btn("✖️ Без эффекта", f"v:{sid}:out:s:none", style="danger")]))

    for spec in chunk:
        lbl = f"{spec.title} · {spec.duration:.1f} с"
        blocks.append(button_row([toggle_btn(lbl, f"v:{sid}:out:s:{spec.slug}", active=(cur == spec.slug))]))

    if total_pages > 1:
        prev_b = btn("⬅️", f"v:{sid}:view:outro:{page - 1}") if page > 0 else disabled_btn()
        next_b = btn("➡️", f"v:{sid}:view:outro:{page + 1}") if page + 1 < total_pages else disabled_btn()
        blocks.append(button_row([prev_b, disabled_btn(f"{page + 1}/{total_pages}"), next_b]))

    blocks.append(button_row([btn("⬅️ Назад", f"v:{sid}:back")]))
    return rich_message(blocks)


def _build_sound_submenu(sess: EditorSession) -> dict[str, Any]:
    sid = sess.sid
    cur = str(sess.state.get("sound_mode", "original"))
    return rich_message(
        [
            heading("🔊 Звук", size=3),
            button_row(
                [
                    toggle_btn("Оригинал", f"v:{sid}:snd:original", active=(cur == "original")),
                    toggle_btn("Без звука", f"v:{sid}:snd:mute", active=(cur == "mute")),
                ]
            ),
            button_row(
                [
                    toggle_btn("Тише 50%", f"v:{sid}:snd:vol50", active=(cur == "vol50")),
                    toggle_btn("Громче 150%", f"v:{sid}:snd:vol150", active=(cur == "vol150")),
                    toggle_btn("Громче 200%", f"v:{sid}:snd:vol200", active=(cur == "vol200")),
                ]
            ),
            button_row(
                [
                    toggle_btn("🎵 Заменить аудио", f"v:{sid}:snd:replace", active=(cur == "replace")),
                ]
            ),
            button_row([btn("⬅️ Назад", f"v:{sid}:back")]),
        ]
    )


def _build_sound_wait_submenu(sess: EditorSession) -> dict[str, Any]:
    sid = sess.sid
    return rich_message(
        [
            heading("🎵 Замена звука", size=3),
            paragraph("Отправьте аудиофайл или голосовое сообщение — оно будет наложено на видео."),
            button_row([btn("⬅️ Назад", f"v:{sid}:view:sound")]),
        ]
    )


def _build_bassboost_submenu(sess: EditorSession) -> dict[str, Any]:
    sid = sess.sid
    cur = int(sess.state.get("bassboost", 0))
    row = [toggle_btn(lbl, f"v:{sid}:bb:{val}", active=(cur == val)) for val, lbl in BASSBOOST_PRESETS]
    blocks: list[dict[str, Any]] = [
        heading("💥 Bassboost", size=3),
        paragraph("Или пришлите число от 100 до 1000."),
        button_row(row),
    ]
    if cur > 0 and cur not in {v for v, _ in BASSBOOST_PRESETS}:
        blocks.insert(2, kv_table([("Сейчас", f"{cur}%")]))
    blocks.append(button_row([btn("⬅️ Назад", f"v:{sid}:back")]))
    return rich_message(blocks)


def _build_circle_align_submenu(sess: EditorSession) -> dict[str, Any]:
    sid = sess.sid
    cur = str(sess.state.get("circle_align", "center"))
    return rich_message(
        [
            heading("🎯 Позиция кадра", size=3),
            button_row([toggle_btn("Верх", f"v:{sid}:cal:top", active=(cur == "top"))]),
            button_row(
                [
                    toggle_btn("Лево", f"v:{sid}:cal:left", active=(cur == "left")),
                    toggle_btn("Центр", f"v:{sid}:cal:center", active=(cur == "center")),
                    toggle_btn("Право", f"v:{sid}:cal:right", active=(cur == "right")),
                ]
            ),
            button_row([toggle_btn("Низ", f"v:{sid}:cal:bottom", active=(cur == "bottom"))]),
            button_row([btn("⬅️ Назад", f"v:{sid}:back")]),
        ]
    )


def _build_circle_bg_submenu(sess: EditorSession) -> dict[str, Any]:
    sid = sess.sid
    cur = str(sess.state.get("circle_bg", "original"))
    return rich_message(
        [
            heading("⬜ Фон для «Вписать»", size=3),
            paragraph("Используется в режиме кружка «🔲 Вписать»."),
            button_row(
                [
                    toggle_btn("Оригинал", f"v:{sid}:cbg:original", active=(cur == "original")),
                    toggle_btn("Размытый", f"v:{sid}:cbg:blur", active=(cur == "blur")),
                ]
            ),
            button_row(
                [
                    toggle_btn("Чёрный", f"v:{sid}:cbg:black", active=(cur == "black")),
                    toggle_btn("Белый", f"v:{sid}:cbg:white", active=(cur == "white")),
                ]
            ),
            button_row([btn("⬅️ Назад", f"v:{sid}:back")]),
        ]
    )


def _build_stretch_submenu(sess: EditorSession) -> dict[str, Any]:
    sid = sess.sid
    cur = str(sess.state.get("video_stretch", "none"))
    blocks: list[dict[str, Any]] = [
        heading("↔️ Растяжение видео", size=3),
        paragraph(
            [
                "Выберите пресет или пришлите пропорции (например ",
                code("16:9"),
                ", ",
                code("1:1"),
                ", ",
                code("2:1"),
                ") или множитель (",
                code("x2"),
                ", ",
                code("h1.5"),
                ").",
            ]
        ),
    ]
    if cur != "none" and cur not in VIDEO_STRETCH_PRESET_KEYS:
        blocks.append(kv_table([("Сейчас", format_video_stretch(cur))]))
    blocks.append(
        button_row([toggle_btn("Оригинал (выкл)", f"v:{sid}:vstr:none", active=(cur == "none"))])
    )
    blocks.append(heading("Пропорции (растянуть в формат)", size=5))
    blocks.append(
        button_row(
            [
                toggle_btn(lbl, f"v:{sid}:vstr:{key}", active=(cur == key))
                for key, lbl, _, _ in VIDEO_STRETCH_ASPECT_PRESETS[:3]
            ]
        )
    )
    blocks.append(
        button_row(
            [
                toggle_btn(lbl, f"v:{sid}:vstr:{key}", active=(cur == key))
                for key, lbl, _, _ in VIDEO_STRETCH_ASPECT_PRESETS[3:]
            ]
        )
    )
    blocks.append(heading("↔️ Шире / ↕️ Выше", size=5))
    blocks.append(
        button_row(
            [
                toggle_btn(lbl, f"v:{sid}:vstr:{key}", active=(cur == key))
                for key, lbl, _, _, _ in VIDEO_STRETCH_MULT_PRESETS[:3]
            ]
        )
    )
    blocks.append(
        button_row(
            [
                toggle_btn(lbl, f"v:{sid}:vstr:{key}", active=(cur == key))
                for key, lbl, _, _, _ in VIDEO_STRETCH_MULT_PRESETS[3:]
            ]
        )
    )
    blocks.append(button_row([btn("⬅️ Назад", f"v:{sid}:back")]))
    return rich_message(blocks)
