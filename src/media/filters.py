"""
Definitions and FFmpeg filtergraph builders for all video & audio presets.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, NamedTuple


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


# ── Bassboost Styles & Detailed Config ────────────────────────────────────────

@dataclass(frozen=True)
class BassboostStyle:
    key: str
    btn_label: str
    short_label: str
    description: str
    default_freq: int
    default_drive: str
    default_width: str
    default_limiter: bool
    default_cut_highs: bool


@dataclass(frozen=True)
class BassboostConfig:
    level: int = 0
    style: str = "clean"
    freq: int = 95
    drive: str = "none"
    width: str = "normal"
    limiter: bool = True
    cut_highs: bool = False


BASSBOOST_STYLES: list[BassboostStyle] = [
    BassboostStyle("clean", "💎 Чистый", "Чистый", "Глубокий бас без хрипа и искажений", 95, "none", "normal", True, False),
    BassboostStyle("sub", "🔊 Сабвуфер", "Саб", "Тяжёлый низкий саббас 40–65 Гц", 55, "soft", "wide", True, False),
    BassboostStyle("punch", "🥁 Панч", "Панч", "Плотный ударный кик / 808", 110, "soft", "narrow", True, False),
    BassboostStyle("phonk", "😈 Фонк", "Фонк", "Перегруженный 808 + чёткие верха", 80, "hard", "normal", True, False),
    BassboostStyle("muffled", "🚗 Машина", "Машина", "Глухой качающий бас как из закрытой машины", 75, "soft", "wide", True, True),
    BassboostStyle("earrape", "💀 Перегруз", "Перегруз", "Максимальный клиппинг и мемный перегруз", 100, "extreme", "wide", False, False),
]
BASSBOOST_STYLE_MAP: dict[str, BassboostStyle] = {s.key: s for s in BASSBOOST_STYLES}

BASSBOOST_PRESETS: list[tuple[int, str]] = [
    (0, "выкл"),
    (150, "150%"),
    (300, "300%"),
    (500, "500%"),
    (666, "666%"),
    (1000, "1000%"),
]

BASSBOOST_FREQ_PRESETS: list[tuple[int, str]] = [
    (45, "45 Гц (саб)"),
    (60, "60 Гц"),
    (80, "80 Гц (808)"),
    (100, "100 Гц"),
    (130, "130 Гц (панч)"),
    (180, "180 Гц (мидбас)"),
]

BASSBOOST_DRIVE_ORDER: list[str] = ["none", "soft", "hard", "extreme"]
BASSBOOST_DRIVE_LABELS: dict[str, str] = {
    "none": "выкл",
    "soft": "Мягкий",
    "hard": "Жёсткий",
    "extreme": "Экстрим",
}

BASSBOOST_WIDTH_ORDER: list[str] = ["narrow", "normal", "wide"]
BASSBOOST_WIDTH_LABELS: dict[str, str] = {
    "narrow": "Узкий",
    "normal": "Средний",
    "wide": "Широкий",
}
_BASSBOOST_WIDTH_Q: dict[str, float] = {
    "narrow": 0.45,
    "normal": 0.70,
    "wide": 1.15,
}


def get_bassboost_config(state: dict[str, Any]) -> BassboostConfig:
    level = int(state.get("bassboost") or 0)
    if level > 0:
        level = max(100, min(1000, level))
    style_key = str(state.get("bb_style") or "clean")
    spec = BASSBOOST_STYLE_MAP.get(style_key, BASSBOOST_STYLES[0])
    freq_raw = state.get("bb_freq")
    freq = max(30, min(250, int(freq_raw))) if freq_raw is not None else spec.default_freq
    drive = str(state.get("bb_drive") or spec.default_drive)
    if drive not in BASSBOOST_DRIVE_LABELS:
        drive = spec.default_drive
    width = str(state.get("bb_width") or spec.default_width)
    if width not in BASSBOOST_WIDTH_LABELS:
        width = spec.default_width
    limiter = bool(spec.default_limiter if state.get("bb_limiter") is None else state.get("bb_limiter"))
    cut_highs = bool(spec.default_cut_highs if state.get("bb_cut_highs") is None else state.get("bb_cut_highs"))
    return BassboostConfig(
        level=level,
        style=spec.key,
        freq=freq,
        drive=drive,
        width=width,
        limiter=limiter,
        cut_highs=cut_highs,
    )


def apply_bassboost_style(state: dict[str, Any], style_key: str) -> None:
    spec = BASSBOOST_STYLE_MAP.get(style_key)
    if not spec:
        return
    state["bb_style"] = spec.key
    state["bb_freq"] = spec.default_freq
    state["bb_drive"] = spec.default_drive
    state["bb_width"] = spec.default_width
    state["bb_limiter"] = spec.default_limiter
    state["bb_cut_highs"] = spec.default_cut_highs
    if int(state.get("bassboost") or 0) <= 0:
        state["bassboost"] = 300


def format_bassboost(level_or_state: int | dict[str, Any]) -> str:
    if isinstance(level_or_state, dict):
        cfg = get_bassboost_config(level_or_state)
        if cfg.level <= 0:
            return "выкл"
        spec = BASSBOOST_STYLE_MAP.get(cfg.style, BASSBOOST_STYLES[0])
        return f"{cfg.level}% {spec.short_label}"
    level = int(level_or_state or 0)
    return "выкл" if level <= 0 else f"{level}%"


def parse_bassboost_input(text: str) -> tuple[int | None, int | None]:
    """
    Parse manual text input in Bassboost submenu.
    Accepts:
      - "450" or "450%" -> (level=450, freq=None)
      - "60hz" / "60 гц" -> (level=None, freq=60)
      - "450 60hz" / "60гц 450%" -> (level=450, freq=60)
      - "0" / "выкл" / "off" -> (level=0, freq=None)
    """
    raw = text.strip().lower()
    if raw in ("0", "выкл", "нет", "off", "none"):
        return 0, None

    level: int | None = None
    freq: int | None = None
    tokens = re.findall(r"\d+\s*(?:%|hz|гц)?", raw)
    if not tokens:
        raise ValueError("Введите силу от 100 до 1000 (например: 450) или частоту (например: 60hz), либо оба значения: 450 60hz.")

    for tok in tokens:
        m = re.fullmatch(r"(\d+)\s*(%|hz|гц)?", tok.strip())
        if not m:
            continue
        val = int(m.group(1))
        unit = m.group(2) or ""
        if unit in ("hz", "гц"):
            if not (30 <= val <= 250):
                raise ValueError("Частота должна быть от 30 до 250 Гц (например: 60hz).")
            freq = val
        elif unit == "%":
            if val == 0:
                level = 0
            elif 100 <= val <= 1000:
                level = val
            else:
                raise ValueError("Сила бассбуста должна быть от 100 до 1000% (или 0 для выключения).")
        else:
            if level is None and (val == 0 or 100 <= val <= 1000):
                level = val
            elif freq is None and 30 <= val <= 250:
                freq = val
            else:
                raise ValueError("Введите силу 100–1000% или частоту 30–250 Гц (например: 450 или 60hz).")

    if level is None and freq is None:
        raise ValueError("Введите силу 100–1000% (например: 450) или частоту 30–250 Гц (например: 60hz).")
    return level, freq


def parse_bassboost_freq(text: str) -> int:
    clean = re.sub(r"\s*(hz|гц)\s*$", "", text.strip().lower())
    if not clean.isdigit() or not (30 <= int(clean) <= 250):
        raise ValueError("Введите частоту от 30 до 250 Гц (например: 65).")
    return int(clean)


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

# ── Video / GIF Stretch Presets ───────────────────────────────────────────────

VIDEO_STRETCH_ASPECT_PRESETS: list[tuple[str, str, str, float]] = [
    ("1_1", "⬜ 1:1", "1:1", 1.0),
    ("16_9", "📺 16:9", "16:9", 16.0 / 9.0),
    ("9_16", "📱 9:16", "9:16", 9.0 / 16.0),
    ("4_3", "🖥 4:3", "4:3", 4.0 / 3.0),
    ("21_9", "🎬 21:9", "21:9", 21.0 / 9.0),
]

VIDEO_STRETCH_MULT_PRESETS: list[tuple[str, str, str, str, float]] = [
    ("w15", "Шире ×1.5", "Шире ×1.5", "width", 1.5),
    ("w20", "Шире ×2", "Шире ×2", "width", 2.0),
    ("w30", "Шире ×3", "Шире ×3", "width", 3.0),
    ("h15", "Выше ×1.5", "Выше ×1.5", "height", 1.5),
    ("h20", "Выше ×2", "Выше ×2", "height", 2.0),
    ("h30", "Выше ×3", "Выше ×3", "height", 3.0),
]

_STRETCH_ASPECT_MAP: dict[str, tuple[str, float]] = {
    k: (short, ratio) for k, _, short, ratio in VIDEO_STRETCH_ASPECT_PRESETS
}
_STRETCH_MULT_MAP: dict[str, tuple[str, str, float]] = {
    k: (short, axis, factor) for k, _, short, axis, factor in VIDEO_STRETCH_MULT_PRESETS
}
VIDEO_STRETCH_PRESET_KEYS: set[str] = {"none", *_STRETCH_ASPECT_MAP, *_STRETCH_MULT_MAP}


def resolve_video_stretch(value: str | None) -> tuple[str, float] | None:
    """
    Resolve stored `video_stretch` state into:
      - None (original aspect ratio)
      - ("aspect", target_w_over_h)
      - ("width", width_multiplier >= 1.0)
      - ("height", height_multiplier >= 1.0)
    """
    if not value or value == "none":
        return None
    if value in _STRETCH_ASPECT_MAP:
        return ("aspect", _STRETCH_ASPECT_MAP[value][1])
    if value in _STRETCH_MULT_MAP:
        _, axis, factor = _STRETCH_MULT_MAP[value]
        return (axis, factor)
    if value.startswith("ar:"):
        parts = value.split(":")
        if len(parts) == 3:
            try:
                w, h = float(parts[1]), float(parts[2])
                if w > 0 and h > 0 and 0.2 <= (w / h) <= 5.0:
                    return ("aspect", w / h)
            except ValueError:
                return None
    if value.startswith("wx:"):
        try:
            k = float(value[3:])
            if abs(k - 1.0) < 1e-4:
                return None
            if 1.0 < k <= 4.0:
                return ("width", k)
            if 0.25 <= k < 1.0:
                return ("height", 1.0 / k)
        except ValueError:
            return None
    if value.startswith("hx:"):
        try:
            k = float(value[3:])
            if abs(k - 1.0) < 1e-4:
                return None
            if 1.0 < k <= 4.0:
                return ("height", k)
            if 0.25 <= k < 1.0:
                return ("width", 1.0 / k)
        except ValueError:
            return None
    return None


def is_valid_video_stretch(value: str | None) -> bool:
    return value == "none" or resolve_video_stretch(value) is not None


def format_video_stretch(value: str | None) -> str:
    if not value or value == "none":
        return "выкл"
    if value in _STRETCH_ASPECT_MAP:
        return _STRETCH_ASPECT_MAP[value][0]
    if value in _STRETCH_MULT_MAP:
        return _STRETCH_MULT_MAP[value][0]
    if value.startswith("ar:"):
        parts = value.split(":")
        if len(parts) == 3:
            return f"{parts[1]}:{parts[2]}"
    if value.startswith("wx:"):
        try:
            k = float(value[3:])
            if k < 1.0:
                return f"Уже ×{k:g}"
            return f"Шире ×{k:g}"
        except ValueError:
            pass
    if value.startswith("hx:"):
        try:
            k = float(value[3:])
            if k < 1.0:
                return f"Ниже ×{k:g}"
            return f"Выше ×{k:g}"
        except ValueError:
            pass
    return "выкл"


def parse_video_stretch(text: str) -> str:
    """
    Parse user-supplied stretch spec into canonical stored state value:
      - "выкл" / "нет" / "оригинал" / "none" / "1" / "x1" -> "none"
      - "16:9", "1:1", "2:1", "9/16", "2.35:1" -> preset key or "ar:<w>:<h>"
      - "x2", "2x", "×1.5", "2.5", "w2", "h1.5" -> preset key or "wx:<k>" / "hx:<k>"
    """
    raw = text.strip().lower().replace(",", ".")
    if raw in ("none", "off", "0", "1", "x1", "1x", "×1", "х1", "выкл", "нет", "оригинал", "сброс"):
        return "none"

    m_ar = re.fullmatch(r"(\d+(?:\.\d+)?)\s*[:/]\s*(\d+(?:\.\d+)?)", raw)
    if m_ar:
        w = float(m_ar.group(1))
        h = float(m_ar.group(2))
        if w <= 0 or h <= 0 or not (0.2 <= (w / h) <= 5.0):
            raise ValueError("Пропорции должны быть от 1:5 до 5:1 (например: 16:9, 1:1, 2:1).")
        ratio = w / h
        for key, _, _, pr in VIDEO_STRETCH_ASPECT_PRESETS:
            if abs(ratio - pr) < 1e-4:
                return key
        return f"ar:{w:g}:{h:g}"

    m_mult = re.fullmatch(r"([whx×х])?\s*(\d+(?:\.\d+)?)\s*([x×х])?", raw)
    if m_mult:
        prefix, num_s, suffix = m_mult.group(1), m_mult.group(2), m_mult.group(3)
        if prefix in ("w", "h") and suffix:
            pass
        k = float(num_s)
        if not (0.25 <= k <= 4.0):
            raise ValueError("Множитель должен быть от 0.25 до 4 (например: x1.5, x2, x3).")
        if abs(k - 1.0) < 1e-4:
            return "none"
        axis = "height" if prefix == "h" else "width"
        if k < 1.0:
            axis = "width" if axis == "height" else "height"
            eff = 1.0 / k
        else:
            eff = k
        for key, _, _, p_axis, p_factor in VIDEO_STRETCH_MULT_PRESETS:
            if p_axis == axis and abs(eff - p_factor) < 1e-4:
                return key
        return f"hx:{eff:g}" if axis == "height" else f"wx:{eff:g}"

    raise ValueError("Не понял формат. Пришлите пропорции (например 16:9, 1:1, 2:1) или множитель (например x2, h1.5).")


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


def build_video_scale_filters(
    stretch: str | None,
    *,
    max_dim: int = 1280,
    ensure_even: bool = True,
) -> list[str]:
    """
    Build FFmpeg video scale filter(s) for rectangular video/GIF/preview output.
    When `stretch` is active, stretches the frame to the requested aspect ratio or
    width/height multiplier (without cropping or padding), keeps dimensions <= `max_dim`,
    rounds to even pixels for H.264, and normalizes SAR to 1:1.
    """
    spec = resolve_video_stretch(stretch)
    if spec is None:
        filters = [f"scale='min({max_dim},iw)':'min({max_dim},ih)':force_original_aspect_ratio=decrease:flags=lanczos"]
        if ensure_even:
            filters.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")
        return filters

    mode, val = spec
    if mode == "aspect":
        r = val
        if r >= 1.0:
            w_expr = f"max(16,trunc(min({max_dim},max(iw*sar,ih*{r:.6f}))/2)*2)"
            h_expr = f"max(16,trunc(min({max_dim},max(iw*sar,ih*{r:.6f}))/{r:.6f}/2)*2)"
        else:
            inv_r = 1.0 / r
            w_expr = f"max(16,trunc(min({max_dim},max(ih,iw*sar*{inv_r:.6f}))*{r:.6f}/2)*2)"
            h_expr = f"max(16,trunc(min({max_dim},max(ih,iw*sar*{inv_r:.6f}))/2)*2)"
    elif mode == "width":
        k = val
        s_expr = f"min(1,min({max_dim}/(iw*sar*{k:.6f}),{max_dim}/ih))"
        w_expr = f"max(16,trunc(iw*sar*{k:.6f}*{s_expr}/2)*2)"
        h_expr = f"max(16,trunc(ih*{s_expr}/2)*2)"
    else:  # height
        k = val
        s_expr = f"min(1,min({max_dim}/(iw*sar),{max_dim}/(ih*{k:.6f})))"
        w_expr = f"max(16,trunc(iw*sar*{s_expr}/2)*2)"
        h_expr = f"max(16,trunc(ih*{k:.6f}*{s_expr}/2)*2)"

    return [f"scale='{w_expr}':'{h_expr}':flags=lanczos", "setsar=1"]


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


def build_bassboost_filter(
    level: int = 0,
    *,
    cfg: BassboostConfig | None = None,
) -> str:
    """
    Build FFmpeg audio filter chain for Bassboost supporting 6 distinct acoustic styles
    plus fine-grained frequency, saturation/drive, bandwidth (Q), limiter, and high-cut.
    """
    if cfg is None:
        cfg = get_bassboost_config({"bassboost": level})
    if not cfg.level or cfg.level <= 0:
        return ""

    clamped = max(100, min(1000, int(cfg.level)))
    t = (clamped - 100) / 900.0  # 0.0 .. 1.0
    freq = max(30, min(250, int(cfg.freq)))
    w = _BASSBOOST_WIDTH_Q.get(cfg.width, 0.70)
    parts: list[str] = []
    has_comp = False

    if cfg.style == "sub":
        gain_db = 5.0 + t * 23.0
        sub_peak_f = max(32, freq - 10)
        parts.append("highpass=f=22")
        parts.append(f"bass=g={gain_db:.1f}:f={freq}:w={w:.2f}")
        parts.append(f"equalizer=f={sub_peak_f}:t=q:w=1.4:g={2.0 + t * 6.0:.1f}")
        parts.append("equalizer=f=240:t=q:w=1.2:g=-2.5")
    elif cfg.style == "punch":
        gain_db = 4.0 + t * 18.0
        punch_f = min(220, freq + 15)
        parts.append("highpass=f=28")
        parts.append(f"bass=g={gain_db:.1f}:f={freq}:w={w:.2f}")
        parts.append(f"equalizer=f={punch_f}:t=q:w=1.1:g={3.0 + t * 9.0:.1f}")
        parts.append("acompressor=threshold=-16dB:ratio=4:attack=3:release=45:makeup=2")
        has_comp = True
    elif cfg.style == "phonk":
        gain_db = 5.5 + t * 22.5
        harm_f = min(240, max(80, freq * 2))
        parts.append("highpass=f=24")
        parts.append(f"bass=g={gain_db:.1f}:f={freq}:w={w:.2f}")
        parts.append(f"equalizer=f={harm_f}:t=q:w=1.3:g={2.5 + t * 6.0:.1f}")
        parts.append(f"equalizer=f=3400:t=q:w=1.4:g={1.5 + t * 2.5:.1f}")
        parts.append("acompressor=threshold=-15dB:ratio=4.5:attack=4:release=50")
        has_comp = True
    elif cfg.style == "muffled":
        gain_db = 6.0 + t * 24.0
        parts.append("highpass=f=22")
        parts.append(f"bass=g={gain_db:.1f}:f={freq}:w={w:.2f}")
        parts.append(f"equalizer=f={max(40, freq)}:t=q:w=1.0:g={2.0 + t * 6.0:.1f}")
    elif cfg.style == "earrape":
        gain_db = 8.0 + t * 30.0
        slam_f = min(250, freq + 40)
        parts.append(f"bass=g={gain_db:.1f}:f={freq}:w={w:.2f}")
        parts.append(f"equalizer=f={slam_f}:t=q:w=0.9:g={4.0 + t * 14.0:.1f}")
        parts.append(f"volume={1.4 + t * 2.2:.2f}")
    else:  # clean
        gain_db = 3.5 + t * 18.5
        parts.append("highpass=f=24")
        parts.append(f"bass=g={gain_db:.1f}:f={freq}:w={w:.2f}")

    if cfg.cut_highs:
        lp_freq = max(750, int(1700 - t * 800)) if cfg.style == "muffled" else 1500
        parts.append(f"lowpass=f={lp_freq}")

    if cfg.drive == "soft":
        thr = max(0.35, 0.85 - t * 0.30)
        parts.append(f"asoftclip=type=tanh:threshold={thr:.2f}:output=1.0")
    elif cfg.drive == "hard":
        thr = max(0.22, 0.60 - t * 0.30)
        prm = min(2.8, 1.5 + t * 1.2)
        parts.append(f"asoftclip=type=atan:threshold={thr:.2f}:param={prm:.2f}:output=1.0")
    elif cfg.drive == "extreme":
        thr = max(0.12, 0.35 - t * 0.20)
        parts.append(f"asoftclip=type=hard:threshold={thr:.2f}:output=1.0")
        if clamped >= 450:
            bits = max(4.0, 9.5 - t * 4.5)
            mix = min(0.45, 0.18 + t * 0.25)
            parts.append(f"acrusher=level_in=1.2:level_out=0.95:bits={bits:.1f}:mix={mix:.2f}")

    if cfg.limiter:
        if clamped >= 450 and not has_comp:
            parts.append("acompressor=threshold=-14dB:ratio=5:attack=5:release=60")
        parts.append("alimiter=limit=0.96")

    return ",".join(parts)


def build_audio_effects_chain(
    *,
    speed: float = 1.0,
    speed_pitch: bool = False,
    bassboost: int = 0,
    bassboost_cfg: BassboostConfig | None = None,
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
    bb = build_bassboost_filter(bassboost, cfg=bassboost_cfg)
    if bb:
        chain.append(bb)
    mst = MASTERING_MAP.get(mastering)
    if mst and mst.ffmpeg_expr:
        chain.append(mst.ffmpeg_expr)
    eff8d = AUDIO_8D_MAP.get(audio_8d)
    if eff8d and eff8d.ffmpeg_expr:
        chain.append(eff8d.ffmpeg_expr)
    return chain
