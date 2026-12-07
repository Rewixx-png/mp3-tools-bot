"""
Live Rich Message progress cards & throttled reporter for downloads and FFmpeg renders.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

from ..media.filters import (
    AUDIO_8D_MAP,
    BASSBOOST_STYLE_MAP,
    CIRCLE_BG_LABELS,
    CIRCLE_FIT_LABELS,
    MASTERING_MAP,
    SLOWED_MAP,
    UNDERWATER_SHORT_LABELS,
    VIDEO_FILTER_MAP,
    VIDEO_SOUND_LABELS,
    format_fade_sec,
    format_speed_btn,
    format_video_stretch,
    get_bassboost_config,
)
from ..media.outros import OutroManager
from ..media.probe import format_duration, format_size
from ..rich import bold, code, heading, kv_table, paragraph, rich_message

log = logging.getLogger(__name__)


@dataclass
class ProgressSnapshot:
    title: str
    stage: str
    percent: float | None = None
    current_sec: float | None = None
    total_sec: float | None = None
    speed_x: float | None = None
    fps: float | None = None
    size_bytes: int | None = None
    total_bytes: int | None = None
    eta_sec: float | None = None
    elapsed_sec: float = 0.0
    resolution: str | None = None
    effects_summary: list[str] = field(default_factory=list)


def render_progress_bar(percent: float | None, width: int = 16) -> str:
    """Render a crisp monospace progress bar with percentage."""
    if percent is None:
        return f"[{'▓' * 4}{'░' * (width - 4)}]  ..."
    clamped = max(0.0, min(100.0, float(percent)))
    filled = int(round((clamped / 100.0) * width))
    filled = max(0, min(width, filled))
    bar = "█" * filled + "░" * (width - filled)
    return f"[{bar}] {int(round(clamped)):3d}%"


def _format_eta(sec: float | None) -> str | None:
    if sec is None or sec < 0 or sec > 36000:
        return None
    s = int(round(sec))
    if s < 60:
        return f"~{s} с"
    m, r = divmod(s, 60)
    return f"~{m} м {r:02d} с"


def _format_elapsed(sec: float) -> str:
    s = max(0, int(round(sec)))
    if s < 60:
        return f"{s} с"
    m, r = divmod(s, 60)
    return f"{m} м {r:02d} с"


def build_progress_card(snap: ProgressSnapshot) -> dict[str, Any]:
    """Build Bot API 10.5 Rich Message card showing real-time processing telemetry."""
    blocks: list[dict[str, Any]] = [
        heading(f"⏳ {snap.title}", size=3),
        paragraph(code(render_progress_bar(snap.percent))),
    ]

    rows: list[tuple[str, str]] = [("⚙️ Этап", snap.stage)]

    if snap.current_sec is not None and snap.total_sec is not None and snap.total_sec > 0:
        cur = min(snap.current_sec, snap.total_sec)
        pct_str = f" · {int(round(snap.percent))}%" if snap.percent is not None else ""
        rows.append(("⏱ Обработано", f"{format_duration(cur)} / {format_duration(snap.total_sec)}{pct_str}"))
    elif snap.size_bytes is not None and snap.total_bytes is not None and snap.total_bytes > 0:
        pct_str = f" · {int(round(snap.percent))}%" if snap.percent is not None else ""
        rows.append(("📥 Скачано", f"{format_size(snap.size_bytes)} / {format_size(snap.total_bytes)}{pct_str}"))

    speed_parts: list[str] = []
    if snap.speed_x is not None and snap.speed_x > 0.01:
        speed_parts.append(f"{snap.speed_x:.1f}x")
    if snap.fps is not None and snap.fps >= 1.0:
        speed_parts.append(f"{int(round(snap.fps))} fps")
    eta_txt = _format_eta(snap.eta_sec)
    if eta_txt:
        speed_parts.append(f"осталось {eta_txt}")
    if speed_parts:
        rows.append(("⚡ Скорость", " · ".join(speed_parts)))

    if snap.resolution:
        rows.append(("📐 Параметры", snap.resolution))

    if snap.size_bytes is not None and snap.size_bytes > 0 and snap.total_bytes is None:
        rows.append(("📦 Размер", format_size(snap.size_bytes)))

    rows.append(("🕐 Прошло", _format_elapsed(snap.elapsed_sec)))

    blocks.append(kv_table(rows))

    if snap.effects_summary:
        blocks.append(paragraph([bold("Эффекты: "), " · ".join(snap.effects_summary)]))

    return rich_message(blocks)


def summarize_video_effects(state: dict[str, Any], outros: OutroManager) -> list[str]:
    fmt = state.get("format", "circle")
    is_visual = fmt in ("circle", "video", "gif")
    tags: list[str] = []

    ts, te = state.get("trim_start"), state.get("trim_end")
    if ts is not None or te is not None:
        tags.append(f"Обрезка {format_duration(float(ts or 0))}–{format_duration(float(te or 0))}")

    spd = float(state.get("speed", 1.0))
    if abs(spd - 1.0) > 1e-4:
        tags.append(f"Скорость {format_speed_btn(spd, bool(state.get('speed_pitch', False)))}")

    if is_visual:
        rot = int(state.get("rotation", 0)) % 360
        if rot:
            tags.append(f"Поворот {rot}°")
        if state.get("mirror"):
            tags.append("Зеркало")
        flt = str(state.get("vfilter", "none"))
        if flt != "none" and flt in VIDEO_FILTER_MAP:
            tags.append(f"Фильтр: {VIDEO_FILTER_MAP[flt].label}")
        if fmt == "circle":
            cfit = str(state.get("circle_fit", "crop"))
            fit_lbl = CIRCLE_FIT_LABELS.get(cfit, cfit).split(" ", 1)[-1]
            if cfit == "fit":
                bg_lbl = CIRCLE_BG_LABELS.get(state.get("circle_bg", "original"), "оригинал")
                tags.append(f"Кружок: {fit_lbl} ({bg_lbl})")
            else:
                tags.append(f"Кружок: {fit_lbl}")
        else:
            vstr = format_video_stretch(state.get("video_stretch"))
            if vstr != "выкл":
                tags.append(f"Растяжение: {vstr}")
            fi = float(state.get("fade_in") or 0.0)
            fo = float(state.get("fade_out") or 0.0)
            if fi > 0:
                tags.append(f"Появление {format_fade_sec(fi)}")
            if fo > 0:
                tags.append(f"Растворение {format_fade_sec(fo)}")
        outro_slug = state.get("outro")
        if outro_slug and outro_slug != "none":
            tags.append(f"Эффект: {outros.label(outro_slug)}")
        if fmt == "video" and state.get("has_spoiler"):
            tags.append("Спойлер")

    if fmt != "gif":
        snd = str(state.get("sound_mode", "original"))
        if snd != "original":
            tags.append(f"Звук: {VIDEO_SOUND_LABELS.get(snd, snd)}")
        bb = get_bassboost_config(state)
        if bb.level > 0:
            st_lbl = BASSBOOST_STYLE_MAP[bb.style].short_label
            tags.append(f"Bassboost {bb.level}% {st_lbl} ({bb.freq} Гц)")
        uw = str(state.get("underwater", "none"))
        if uw != "none" and uw in UNDERWATER_SHORT_LABELS:
            tags.append(f"Подводный: {UNDERWATER_SHORT_LABELS[uw]}")

    return tags


def summarize_audio_effects(state: dict[str, Any]) -> list[str]:
    tags: list[str] = []

    ts, te = state.get("trim_start"), state.get("trim_end")
    if ts is not None or te is not None:
        tags.append(f"Обрезка {format_duration(float(ts or 0))}–{format_duration(float(te or 0))}")

    bb = get_bassboost_config(state)
    if bb.level > 0:
        st_lbl = BASSBOOST_STYLE_MAP[bb.style].short_label
        tags.append(f"Bassboost {bb.level}% {st_lbl} ({bb.freq} Гц)")

    mst = str(state.get("mastering", "none"))
    if mst != "none" and mst in MASTERING_MAP:
        tags.append(f"Мастеринг: {MASTERING_MAP[mst].label}")

    slw = str(state.get("slowed", "none"))
    if slw != "none" and slw in SLOWED_MAP:
        tags.append(f"Slowed: {SLOWED_MAP[slw].label}")

    e8d = str(state.get("audio_8d", "none"))
    if e8d != "none" and e8d in AUDIO_8D_MAP:
        tags.append(f"8D: {AUDIO_8D_MAP[e8d].label}")

    uw = str(state.get("underwater", "none"))
    if uw != "none" and uw in UNDERWATER_SHORT_LABELS:
        tags.append(f"Подводный: {UNDERWATER_SHORT_LABELS[uw]}")

    spd = float(state.get("speed", 1.0))
    if abs(spd - 1.0) > 1e-4:
        tags.append(f"Скорость {format_speed_btn(spd, bool(state.get('speed_pitch', False)))}")

    return tags


class LiveProgressReporter:
    """
    Sends a single Rich Message progress card and edits it cleanly with throttling
    while keeping Telegram chat_action alive. Errors never abort the parent job.
    """

    def __init__(
        self,
        api: Any,
        chat_id: int,
        title: str,
        *,
        chat_action: str | None = None,
        effects_summary: list[str] | None = None,
        min_interval: float = 1.2,
    ) -> None:
        self.api = api
        self.chat_id = chat_id
        self.title = title
        self.chat_action = chat_action
        self.effects_summary = list(effects_summary or [])
        self.min_interval = min_interval
        self.message_id: int | None = None
        self._started_at = time.monotonic()
        self._last_edit_at = 0.0
        self._last_action_at = 0.0
        self._last_rendered: tuple[Any, ...] | None = None

    async def start(self, stage: str, *, percent: float | None = 0.0, total_bytes: int | None = None) -> None:
        snap = ProgressSnapshot(
            title=self.title,
            stage=stage,
            percent=percent,
            size_bytes=0 if total_bytes else None,
            total_bytes=total_bytes,
            elapsed_sec=0.0,
            effects_summary=self.effects_summary,
        )
        try:
            msg = await self.api.send_rich_message(
                self.chat_id,
                build_progress_card(snap),
                disable_notification=True,
            )
            if isinstance(msg, dict) and msg.get("message_id"):
                self.message_id = int(msg["message_id"])
            self._last_edit_at = time.monotonic()
            self._last_rendered = self._sig(snap)
        except Exception as exc:
            log.debug("Failed to send progress card: %s", exc)
        await self._maybe_chat_action(force=True)

    async def update(
        self,
        *,
        stage: str,
        percent: float | None = None,
        current_sec: float | None = None,
        total_sec: float | None = None,
        speed_x: float | None = None,
        fps: float | None = None,
        size_bytes: int | None = None,
        total_bytes: int | None = None,
        eta_sec: float | None = None,
        resolution: str | None = None,
        force: bool = False,
    ) -> None:
        now = time.monotonic()
        await self._maybe_chat_action(force=False)
        if not self.message_id:
            return
        if not force and (now - self._last_edit_at) < self.min_interval:
            return

        snap = ProgressSnapshot(
            title=self.title,
            stage=stage,
            percent=percent,
            current_sec=current_sec,
            total_sec=total_sec,
            speed_x=speed_x,
            fps=fps,
            size_bytes=size_bytes,
            total_bytes=total_bytes,
            eta_sec=eta_sec,
            elapsed_sec=now - self._started_at,
            resolution=resolution,
            effects_summary=self.effects_summary,
        )
        sig = self._sig(snap)
        if not force and sig == self._last_rendered:
            return

        try:
            await self.api.edit_rich_message(
                self.chat_id,
                self.message_id,
                build_progress_card(snap),
            )
            self._last_edit_at = now
            self._last_rendered = sig
        except Exception as exc:
            log.debug("Progress card edit skipped: %s", exc)

    async def close(self) -> None:
        if self.message_id:
            mid = self.message_id
            self.message_id = None
            try:
                await self.api.delete_message(self.chat_id, mid)
            except Exception:
                pass

    async def _maybe_chat_action(self, *, force: bool) -> None:
        if not self.chat_action:
            return
        now = time.monotonic()
        if force or (now - self._last_action_at) >= 4.5:
            self._last_action_at = now
            try:
                await self.api.send_chat_action(self.chat_id, self.chat_action)
            except Exception:
                pass

    @staticmethod
    def _sig(snap: ProgressSnapshot) -> tuple[Any, ...]:
        return (
            snap.stage,
            int(round(snap.percent)) if snap.percent is not None else None,
            int(snap.current_sec) if snap.current_sec is not None else None,
            int((snap.size_bytes or 0) // 65536),
            snap.resolution,
            int(snap.elapsed_sec),
        )
