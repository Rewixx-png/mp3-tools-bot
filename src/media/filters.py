"""
Definitions and FFmpeg filtergraph builders for all video & audio presets.
"""
from __future__ import annotations

from typing import NamedTuple


class Preset(NamedTuple):
    key: str
    label: str
    ffmpeg_expr: str


# ── Video Color Filters (matching screenshot order) ───────────────────────────

VIDEO_FILTERS: list[Preset] = [
    Preset("none", "Без фильтра", ""),
    Preset("bw", "Ч/Б", "hue=s=0"),
    Preset("noir", "Нуар", "hue=s=0,eq=contrast=1.45:brightness=-0.05:gamma=0.9"),
    Preset("sepia", "Сепия", "colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131"),
    Preset(
        "vintage",
        "Винтаж",
        "curves=r='0/0.05 0.5/0.55 1/0.92':g='0/0.02 0.5/0.5 1/0.88':b='0/0.08 0.5/0.45 1/0.78',eq=saturation=0.82:contrast=1.08",
    ),
    Preset("vivid", "Яркий", "eq=saturation=1.55:contrast=1.12:brightness=0.03"),
    Preset("warm", "Тёплый", "colorchannelmixer=1.08:0:0:0:0:1.0:0:0:0:0:0.85,eq=saturation=1.12"),
    Preset("cool", "Холодный", "colorchannelmixer=0.86:0:0:0:0:0.98:0:0:0:0:1.15,eq=saturation=1.08"),
    Preset(
        "vhs",
        "VHS",
        "eq=contrast=1.15:saturation=1.25:brightness=0.02,noise=alls=14:allf=t+u,colorchannelmixer=1.04:0:0:0:0:0.96:0:0:0:0:1.06",
    ),
    Preset("negative", "Негатив", "negate"),
]

VIDEO_FILTER_MAP: dict[str, Preset] = {p.key: p for p in VIDEO_FILTERS}

# ── Speed Presets ─────────────────────────────────────────────────────────────

SPEED_OPTIONS: list[tuple[float, str]] = [
    (0.5, "x0.5"),
    (0.75, "x0.75"),
    (1.0, "x1"),
    (1.25, "x1.25"),
    (1.5, "x1.5"),
    (2.0, "x2"),
]


def format_speed(speed: float) -> str:
    for val, lbl in SPEED_OPTIONS:
        if abs(speed - val) < 1e-4:
            return lbl
    return f"x{speed:g}"


def format_speed_btn(speed: float, speed_pitch: bool) -> str:
    lbl = format_speed(speed)
    if speed_pitch and abs(speed - 1.0) > 1e-4:
        return f"{lbl} 🎙"
    return lbl


# ── Bassboost Presets ─────────────────────────────────────────────────────────

BASSBOOST_PRESETS: list[tuple[int, str]] = [
    (0, "выкл"),
    (200, "200%"),
    (300, "300%"),
    (666, "666%"),
    (1000, "1000%"),
]


def format_bassboost(level: int) -> str:
    return "выкл" if not level or level <= 0 else f"{level}%"


# ── Audio Editor Effects ──────────────────────────────────────────────────────

MASTERING_OPTIONS: list[Preset] = [
    Preset("none", "выкл", ""),
    Preset(
        "light",
        "Лёгкий",
        "equalizer=f=65:t=q:w=1:g=2,equalizer=f=12000:t=q:w=1:g=2,loudnorm=I=-14:TP=-1.5:LRA=11",
    ),
    Preset(
        "club",
        "Клубный",
        "bass=g=4:f=90:w=0.6,equalizer=f=10000:t=q:w=1:g=3,acompressor=threshold=-18dB:ratio=3:attack=10:release=100,loudnorm=I=-11:TP=-1:LRA=8",
    ),
    Preset(
        "vocal",
        "Вокал",
        "highpass=f=80,equalizer=f=3000:t=q:w=1.2:g=3.5,acompressor=threshold=-20dB:ratio=3:attack=5:release=80,loudnorm=I=-14:TP=-1.5:LRA=9",
    ),
    Preset(
        "loud",
        "Громкий",
        "acompressor=threshold=-16dB:ratio=4:attack=5:release=60,alimiter=limit=0.95,loudnorm=I=-9:TP=-0.8:LRA=6",
    ),
]
MASTERING_MAP = {p.key: p for p in MASTERING_OPTIONS}


SLOWED_OPTIONS: list[Preset] = [
    Preset("none", "выкл", ""),
    Preset("light", "Лёгкий", "aresample=44100,asetrate=44100*0.92,aresample=44100,aecho=0.8:0.88:45:0.25"),
    Preset("classic", "Классика", "aresample=44100,asetrate=44100*0.85,aresample=44100,aecho=0.8:0.88:60|95:0.35|0.25"),
    Preset("deep", "Глубокий", "aresample=44100,asetrate=44100*0.76,aresample=44100,aecho=0.8:0.9:75|125:0.42|0.28"),
]
SLOWED_MAP = {p.key: p for p in SLOWED_OPTIONS}
SLOWED_SPEED_MULT = {"none": 1.0, "light": 0.92, "classic": 0.85, "deep": 0.76}


AUDIO_8D_OPTIONS: list[Preset] = [
    Preset("none", "выкл", ""),
    Preset("slow", "Медленный", "aformat=channel_layouts=stereo,apulsator=hz=0.12:amount=0.85,aecho=0.8:0.88:35:0.16"),
    Preset("medium", "Средний", "aformat=channel_layouts=stereo,apulsator=hz=0.22:amount=0.88,aecho=0.8:0.88:35:0.18"),
    Preset("fast", "Быстрый", "aformat=channel_layouts=stereo,apulsator=hz=0.40:amount=0.90,aecho=0.8:0.88:30:0.18"),
]
AUDIO_8D_MAP = {p.key: p for p in AUDIO_8D_OPTIONS}


# ── Circle Layout & Video Sound Options ───────────────────────────────────────

CIRCLE_FIT_LABELS = {
    "crop": "✂️ Обрезать",
    "fit": "🔲 Вписать",
    "stretch": "↔️ Растянуть",
}

CIRCLE_ALIGN_LABELS = {
    "center": "Центр",
    "top": "Верх",
    "bottom": "Низ",
    "left": "Лево",
    "right": "Право",
}

CIRCLE_BG_LABELS = {
    "original": "оригинал",
    "black": "чёрный",
    "white": "белый",
    "blur": "размытый",
}

VIDEO_SOUND_LABELS = {
    "original": "Оригинал",
    "mute": "Без звука",
    "replace": "Своё аудио",
    "vol50": "Тише 50%",
    "vol150": "Громче 150%",
    "vol200": "Громче 200%",
}

VIDEO_SOUND_VOLUME = {
    "original": 1.0,
    "vol50": 0.5,
    "vol150": 1.5,
    "vol200": 2.0,
}


# ── Filtergraph Builders ──────────────────────────────────────────────────────

def build_video_transform_list(rotation: int, mirror: bool, vfilter: str) -> list[str]:
    """Returns FFmpeg `-vf` filters for rotation, horizontal flip, and color grade."""
    vf: list[str] = []
    rot = rotation % 360
    if rot == 90:
        vf.append("transpose=1")
    elif rot == 180:
        vf.append("hflip,vflip")
    elif rot == 270:
        vf.append("transpose=2")
    if mirror:
        vf.append("hflip")
    preset = VIDEO_FILTER_MAP.get(vfilter)
    if preset and preset.ffmpeg_expr:
        vf.append(preset.ffmpeg_expr)
    return vf


def _crop_xy(align: str) -> tuple[str, str]:
    if align == "top":
        return "(iw-min(iw\\,ih))/2", "0"
    if align == "bottom":
        return "(iw-min(iw\\,ih))/2", "ih-min(iw\\,ih)"
    if align == "left":
        return "0", "(ih-min(iw\\,ih))/2"
    if align == "right":
        return "iw-min(iw\\,ih)", "(ih-min(iw\\,ih))/2"
    return "(iw-min(iw\\,ih))/2", "(ih-min(iw\\,ih))/2"


def _overlay_xy(align: str) -> tuple[str, str]:
    if align == "top":
        return "(W-w)/2", "0"
    if align == "bottom":
        return "(W-w)/2", "H-h"
    if align == "left":
        return "0", "(H-h)/2"
    if align == "right":
        return "W-w", "(H-h)/2"
    return "(W-w)/2", "(H-h)/2"


def _pad_xy(align: str) -> tuple[str, str]:
    if align == "top":
        return "(ow-iw)/2", "0"
    if align == "bottom":
        return "(ow-iw)/2", "oh-ih"
    if align == "left":
        return "0", "(oh-ih)/2"
    if align == "right":
        return "ow-iw", "(oh-ih)/2"
    return "(ow-iw)/2", "(oh-ih)/2"


def build_circle_graph(
    in_label: str,
    out_label: str,
    *,
    size: int = 512,
    fit_mode: str = "crop",
    align: str = "center",
    bg_mode: str = "original",
) -> str:
    """
    Build an FFmpeg filter_complex segment transforming `[in_label]` into a
    square `size x size` stream `[out_label]` for Telegram video notes.
    """
    if fit_mode == "stretch":
        return f"[{in_label}]scale={size}:{size}:flags=lanczos,setsar=1[{out_label}]"

    if fit_mode == "fit":
        if bg_mode in ("black", "white"):
            px, py = _pad_xy(align)
            color = "black" if bg_mode == "black" else "white"
            return (
                f"[{in_label}]scale={size}:{size}:force_original_aspect_ratio=decrease:flags=lanczos,"
                f"pad={size}:{size}:{px}:{py}:color={color},"
                f"setsar=1[{out_label}]"
            )
        ox, oy = _overlay_xy(align)
        # original (soft blur) or blur (strong blur) blurred video background
        blur_sigma = "18" if bg_mode == "original" else "32"
        return (
            f"[{in_label}]split=2[__bg_in][__fg_in];"
            f"[__bg_in]scale={size}:{size}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={size}:{size},gblur=sigma={blur_sigma}[__bg];"
            f"[__fg_in]scale={size}:{size}:force_original_aspect_ratio=decrease:flags=lanczos[__fg];"
            f"[__bg][__fg]overlay={ox}:{oy},setsar=1[{out_label}]"
        )

    # Default: crop to square with anchor align
    cx, cy = _crop_xy(align)
    return (
        f"[{in_label}]crop=min(iw\\,ih):min(iw\\,ih):{cx}:{cy},"
        f"scale={size}:{size}:flags=lanczos,setsar=1[{out_label}]"
    )


def _atempo_chain(speed: float) -> list[str]:
    if abs(speed - 1.0) < 1e-4:
        return []
    filters: list[str] = []
    remaining = float(speed)
    while remaining > 2.0:
        filters.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5:
        filters.append("atempo=0.5")
        remaining /= 0.5
    if abs(remaining - 1.0) > 1e-4:
        filters.append(f"atempo={remaining:.4f}")
    return filters


def build_bassboost_filter(level: int) -> str:
    """Map bassboost percentage (100..1000) to punchy, clean FFmpeg bass filter."""
    if not level or level <= 0:
        return ""
    clamped = max(100, min(1000, int(level)))
    # Smoothly map 100..1000 -> +2.5 dB .. +25 dB
    gain_db = 2.5 + ((clamped - 100) / 900.0) * 22.5
    freq = 105 if clamped <= 300 else (92 if clamped <= 700 else 85)
    parts = [f"bass=g={gain_db:.1f}:f={freq}:w=0.65"]
    if clamped >= 500:
        parts.append("acompressor=threshold=-14dB:ratio=5:attack=5:release=60")
    parts.append("alimiter=limit=0.96")
    return ",".join(parts)


def build_audio_effects_chain(
    *,
    speed: float = 1.0,
    speed_pitch: bool = False,
    bassboost: int = 0,
    mastering: str = "none",
    slowed: str = "none",
    audio_8d: str = "none",
    volume: float = 1.0,
) -> list[str]:
    chain: list[str] = []
    if abs(volume - 1.0) > 1e-4:
        chain.append(f"volume={volume:.2f}")
    if abs(speed - 1.0) > 1e-4:
        if speed_pitch:
            chain.append(f"aresample=44100,asetrate=44100*{speed:.4f},aresample=44100")
        else:
            chain.extend(_atempo_chain(speed))
    slw = SLOWED_MAP.get(slowed)
    if slw and slw.ffmpeg_expr:
        chain.append(slw.ffmpeg_expr)
    bb = build_bassboost_filter(bassboost)
    if bb:
        chain.append(bb)
    mst = MASTERING_MAP.get(mastering)
    if mst and mst.ffmpeg_expr:
        chain.append(mst.ffmpeg_expr)
    eff8d = AUDIO_8D_MAP.get(audio_8d)
    if eff8d and eff8d.ffmpeg_expr:
        chain.append(eff8d.ffmpeg_expr)
    return chain
