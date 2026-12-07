"""
Rich Message UI builders for Audio Editor and all its submenus:
  - Main editor (cover photo + metadata table + Аудио/Голосовое + Эффекты + Трек)
  - 💥 Bassboost
  - 🎚 Мастеринг
  - 🎧 Slowed+Reverb
  - 🔄 8D
  - ⏩ Скорость
  - ✂️ Обрезка
  - ✏️ Исполнитель / ✏️ Название / 🖼 Обложка
"""
from __future__ import annotations

from typing import Any

from ..db import EditorSession, MediaRecord
from ..media.filters import (
    AUDIO_8D_MAP,
    AUDIO_8D_OPTIONS,
    MASTERING_MAP,
    MASTERING_OPTIONS,
    SLOWED_MAP,
    SLOWED_OPTIONS,
    SPEED_OPTIONS,
    format_bassboost,
    format_speed_btn,
    format_underwater_btn,
)
from .bassboost import build_bassboost_freq_submenu, build_bassboost_submenu
from .underwater import (
    build_underwater_fade_side_submenu,
    build_underwater_range_submenu,
    build_underwater_submenu,
)
from ..media.probe import format_audio_meta, format_duration
from ..media.processor import estimate_effective_duration
from ..rich import (
    btn,
    button_row,
    close_row,
    code,
    heading,
    kv_table,
    paragraph,
    photo_block,
    rich_message,
    toggle_btn,
)


def default_audio_state(rec: MediaRecord) -> dict[str, Any]:
    return {
        "format": "voice" if rec.kind == "voice" else "audio",
        "artist": rec.artist,
        "title": rec.title,
        "cover_path": rec.cover_path,
        "bassboost": 0,
        "mastering": "none",
        "slowed": "none",
        "audio_8d": "none",
        "underwater": "none",
        "uw_start": None,
        "uw_end": None,
        "uw_fade_in": 0.0,
        "uw_fade_out": 0.0,
        "speed": 1.0,
        "speed_pitch": False,
        "trim_start": None,
        "trim_end": None,
    }


def _format_trim_label(state: dict[str, Any]) -> str:
    ts = state.get("trim_start")
    te = state.get("trim_end")
    if ts is None and te is None:
        return "весь трек"
    return f"{format_duration(float(ts or 0))}–{format_duration(float(te or 0))}"


def render_audio_editor_view(
    sess: EditorSession,
    rec: MediaRecord,
    *,
    cover_media: str | None = None,
) -> dict[str, Any]:
    view = sess.view or "main"
    if view == "bassboost":
        return build_bassboost_submenu(sess, "a")
    if view == "bb_freq":
        return build_bassboost_freq_submenu(sess, "a")
    if view == "mastering":
        return _build_mastering_submenu(sess)
    if view == "slowed":
        return _build_slowed_submenu(sess)
    if view == "8d":
        return _build_8d_submenu(sess)
    if view == "underwater":
        return build_underwater_submenu(
            sess, "a", max(0.5, estimate_effective_duration(rec.duration, sess.state, is_audio=True))
        )
    if view == "uw_range":
        return build_underwater_range_submenu(
            sess, "a", max(0.5, estimate_effective_duration(rec.duration, sess.state, is_audio=True))
        )
    if view == "uw_fin":
        return build_underwater_fade_side_submenu(
            sess, "a", max(0.5, estimate_effective_duration(rec.duration, sess.state, is_audio=True)), "in"
        )
    if view == "uw_fout":
        return build_underwater_fade_side_submenu(
            sess, "a", max(0.5, estimate_effective_duration(rec.duration, sess.state, is_audio=True)), "out"
        )
    if view == "speed":
        return _build_speed_submenu(sess)
    if view == "trim":
        return _build_trim_submenu(sess, rec)
    if view == "inp_artist":
        return _build_text_input_submenu(sess, "artist")
    if view == "inp_title":
        return _build_text_input_submenu(sess, "title")
    if view == "inp_cover":
        return _build_cover_input_submenu(sess, cover_media=cover_media)
    return _build_main_audio_view(sess, rec, cover_media=cover_media)


def _build_main_audio_view(
    sess: EditorSession,
    rec: MediaRecord,
    *,
    cover_media: str | None,
) -> dict[str, Any]:
    sid = sess.sid
    st = sess.state
    fmt = st.get("format", "audio")

    blocks: list[dict[str, Any]] = [close_row(f"a:{sid}:close")]

    if cover_media:
        blocks.append(photo_block(cover_media))

    blocks.append(heading("🎵 Аудиоредактор", size=3))

    blocks.append(
        kv_table(
            [
                ("🎤 Исполнитель", st.get("artist") or "нет"),
                ("🎵 Название", st.get("title") or "нет"),
                ("⏱ Длительность", format_duration(rec.duration)),
                ("📁 Файл", format_audio_meta(rec.size_bytes, rec.codec, rec.bitrate_kbps)),
            ]
        )
    )

    # ── Формат ────────────────────────────────────────────────────────────────
    blocks.append(heading("Формат", size=5))
    blocks.append(
        button_row(
            [
                toggle_btn("🎵 Аудио", f"a:{sid}:fmt:audio", active=(fmt == "audio")),
                toggle_btn("🎤 Голосовое", f"a:{sid}:fmt:voice", active=(fmt == "voice")),
            ]
        )
    )

    # ── Эффекты ───────────────────────────────────────────────────────────────
    bb_lbl = format_bassboost(st)
    mst_lbl = MASTERING_MAP.get(st.get("mastering", "none"), MASTERING_OPTIONS[0]).label
    slw_lbl = SLOWED_MAP.get(st.get("slowed", "none"), SLOWED_OPTIONS[0]).label
    e8d_lbl = AUDIO_8D_MAP.get(st.get("audio_8d", "none"), AUDIO_8D_OPTIONS[0]).label
    uw_lbl = format_underwater_btn(st)
    spd_lbl = format_speed_btn(float(st.get("speed", 1.0)), bool(st.get("speed_pitch", False)))

    blocks.append(heading("Эффекты", size=5))
    blocks.append(
        button_row(
            [
                btn(f"💥 Bassboost: {bb_lbl}", f"a:{sid}:view:bassboost"),
                btn(f"🎚 Мастеринг: {mst_lbl}", f"a:{sid}:view:mastering"),
            ]
        )
    )
    blocks.append(
        button_row(
            [
                btn(f"🎧 Slowed+Reverb: {slw_lbl}", f"a:{sid}:view:slowed"),
                btn(f"🔄 8D: {e8d_lbl}", f"a:{sid}:view:8d"),
            ]
        )
    )
    blocks.append(
        button_row(
            [
                btn(f"🌊 Подводный: {uw_lbl}", f"a:{sid}:view:underwater"),
                btn(f"⏩ Скорость: {spd_lbl}", f"a:{sid}:view:speed"),
            ]
        )
    )
    blocks.append(button_row([btn(f"✂️ Обрезка: {_format_trim_label(st)}", f"a:{sid}:view:trim")]))

    # ── Трек (только для формата Аудио) ───────────────────────────────────────
    if fmt == "audio":
        blocks.append(heading("Трек", size=5))
        blocks.append(
            button_row(
                [
                    btn("✏️ Исполнитель", f"a:{sid}:view:inp_artist"),
                    btn("✏️ Название", f"a:{sid}:view:inp_title"),
                ]
            )
        )
        blocks.append(
            button_row(
                [
                    btn("🖼 Обложка", f"a:{sid}:view:inp_cover"),
                    btn("⚙️ Мои настройки", f"a:{sid}:apply_def"),
                ]
            )
        )
        blocks.append(button_row([btn("✅ Отправить трек", f"a:{sid}:go", style="success")]))
    else:
        blocks.append(button_row([btn("✅ Отправить голосовое", f"a:{sid}:go", style="success")]))

    return rich_message(blocks)


# ── Submenus ──────────────────────────────────────────────────────────────────

def _build_mastering_submenu(sess: EditorSession) -> dict[str, Any]:
    sid = sess.sid
    cur = str(sess.state.get("mastering", "none"))
    return rich_message(
        [
            heading("🎚 Мастеринг", size=3),
            paragraph("Улучшение баланса частот и громкости трека."),
            button_row([toggle_btn(p.label, f"a:{sid}:mst:{p.key}", active=(cur == p.key)) for p in MASTERING_OPTIONS[:3]]),
            button_row([toggle_btn(p.label, f"a:{sid}:mst:{p.key}", active=(cur == p.key)) for p in MASTERING_OPTIONS[3:]]),
            button_row([btn("⬅️ Назад", f"a:{sid}:back")]),
        ]
    )


def _build_slowed_submenu(sess: EditorSession) -> dict[str, Any]:
    sid = sess.sid
    cur = str(sess.state.get("slowed", "none"))
    return rich_message(
        [
            heading("🎧 Slowed + Reverb", size=3),
            paragraph("Замедление с понижением тона и атмосферным эхом."),
            button_row([toggle_btn(p.label, f"a:{sid}:slw:{p.key}", active=(cur == p.key)) for p in SLOWED_OPTIONS[:2]]),
            button_row([toggle_btn(p.label, f"a:{sid}:slw:{p.key}", active=(cur == p.key)) for p in SLOWED_OPTIONS[2:]]),
            button_row([btn("⬅️ Назад", f"a:{sid}:back")]),
        ]
    )


def _build_8d_submenu(sess: EditorSession) -> dict[str, Any]:
    sid = sess.sid
    cur = str(sess.state.get("audio_8d", "none"))
    return rich_message(
        [
            heading("🔄 8D-эффект", size=3),
            paragraph("Объёмное вращение звука вокруг головы (лучше слушать в наушниках)."),
            button_row([toggle_btn(p.label, f"a:{sid}:8d:{p.key}", active=(cur == p.key)) for p in AUDIO_8D_OPTIONS[:2]]),
            button_row([toggle_btn(p.label, f"a:{sid}:8d:{p.key}", active=(cur == p.key)) for p in AUDIO_8D_OPTIONS[2:]]),
            button_row([btn("⬅️ Назад", f"a:{sid}:back")]),
        ]
    )


def _build_speed_submenu(sess: EditorSession) -> dict[str, Any]:
    sid = sess.sid
    cur = float(sess.state.get("speed", 1.0))
    pitch_on = bool(sess.state.get("speed_pitch", False))
    row1 = [toggle_btn(lbl, f"a:{sid}:spd:{val:g}", active=abs(cur - val) < 1e-4) for val, lbl in SPEED_OPTIONS[:3]]
    row2 = [toggle_btn(lbl, f"a:{sid}:spd:{val:g}", active=abs(cur - val) < 1e-4) for val, lbl in SPEED_OPTIONS[3:]]
    pitch_lbl = "🎙 Менять голос (тон): вкл" if pitch_on else "🎙 Менять голос (тон): выкл"
    return rich_message(
        [
            heading("⏩ Скорость", size=3),
            paragraph("Если включить изменение голоса: при ускорении он станет выше (писклявым), при замедлении — ниже (грубым)."),
            button_row(row1),
            button_row(row2),
            button_row([toggle_btn(pitch_lbl, f"a:{sid}:spitch", active=pitch_on)]),
            button_row([btn("⬅️ Назад", f"a:{sid}:back")]),
        ]
    )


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
                btn("Первые 15 с", f"a:{sid}:trim:f15"),
                btn("Первые 30 с", f"a:{sid}:trim:f30"),
                btn("Последние 15 с", f"a:{sid}:trim:l15"),
            ]
        ),
        button_row([btn("Последние 30 с", f"a:{sid}:trim:l30")]),
    ]
    if st.get("trim_start") is not None or st.get("trim_end") is not None:
        blocks.append(button_row([btn("♻️ Сбросить (весь трек)", f"a:{sid}:trim:reset")]))
    blocks.append(button_row([btn("⬅️ Назад", f"a:{sid}:back")]))
    return rich_message(blocks)


def _build_text_input_submenu(sess: EditorSession, field: str) -> dict[str, Any]:
    sid = sess.sid
    st = sess.state
    if field == "artist":
        title = "✏️ Исполнитель"
        cur = st.get("artist") or "нет"
        prompt = "Пришлите нового исполнителя текстовым сообщением."
        clr_cb = f"a:{sid}:clr:artist"
        has_val = bool(st.get("artist"))
    else:
        title = "✏️ Название"
        cur = st.get("title") or "нет"
        prompt = "Пришлите новое название трека текстовым сообщением."
        clr_cb = f"a:{sid}:clr:title"
        has_val = bool(st.get("title"))

    blocks: list[dict[str, Any]] = [
        heading(title, size=3),
        kv_table([("Сейчас", cur)]),
        paragraph(prompt),
    ]
    if has_val:
        blocks.append(button_row([btn("🗑 Очистить", clr_cb, style="danger")]))
    blocks.append(button_row([btn("⬅️ Назад", f"a:{sid}:back")]))
    return rich_message(blocks)


def _build_cover_input_submenu(sess: EditorSession, *, cover_media: str | None) -> dict[str, Any]:
    sid = sess.sid
    blocks: list[dict[str, Any]] = []
    if cover_media:
        blocks.append(photo_block(cover_media))
    blocks.append(heading("🖼 Обложка трека", size=3))
    blocks.append(paragraph("Пришлите новую картинку (фото) для обложки трека."))
    if sess.state.get("cover_path"):
        blocks.append(button_row([btn("🗑 Удалить обложку", f"a:{sid}:clr:cover", style="danger")]))
    blocks.append(button_row([btn("⬅️ Назад", f"a:{sid}:back")]))
    return rich_message(blocks)
