"""
Video FFmpeg filter presets, transforms, circle layout, stretch/aspect scaling,
and Fade In / Fade Out duration validation helpers.
"""
from __future__ import annotations

import re
from typing import Any, NamedTuple

import settings


class Preset(NamedTuple):
    key: str
    label: str
    ffmpeg_expr: str


# ── Video Color Filters ───────────────────────────────────────────────────────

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

# ── Circle Layout Labels ──────────────────────────────────────────────────────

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

# ── Video / GIF Stretch Presets & Parsers ─────────────────────────────────────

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
                if w > 0 and h > 0 and settings.STRETCH_RATIO_MIN <= (w / h) <= settings.STRETCH_RATIO_MAX:
                    return ("aspect", w / h)
            except ValueError:
                return None
    if value.startswith("wx:"):
        try:
            k = float(value[3:])
            if abs(k - 1.0) < 1e-4:
                return None
            if 1.0 < k <= settings.STRETCH_MULT_MAX:
                return ("width", k)
            if settings.STRETCH_MULT_MIN <= k < 1.0:
                return ("height", 1.0 / k)
        except ValueError:
            return None
    if value.startswith("hx:"):
        try:
            k = float(value[3:])
            if abs(k - 1.0) < 1e-4:
                return None
            if 1.0 < k <= settings.STRETCH_MULT_MAX:
                return ("height", k)
            if settings.STRETCH_MULT_MIN <= k < 1.0:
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
            return f"Уже ×{k:g}" if k < 1.0 else f"Шире ×{k:g}"
        except ValueError:
            pass
    if value.startswith("hx:"):
        try:
            k = float(value[3:])
            return f"Ниже ×{k:g}" if k < 1.0 else f"Выше ×{k:g}"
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
        if w <= 0 or h <= 0 or not (settings.STRETCH_RATIO_MIN <= (w / h) <= settings.STRETCH_RATIO_MAX):
            raise ValueError("Пропорции должны быть от 1:5 до 5:1 (например: 16:9, 1:1, 2:1).")
        ratio = w / h
        for key, _, _, pr in VIDEO_STRETCH_ASPECT_PRESETS:
            if abs(ratio - pr) < 1e-4:
                return key
        return f"ar:{w:g}:{h:g}"

    m_mult = re.fullmatch(r"([whx×х])?\s*(\d+(?:\.\d+)?)\s*([x×х])?", raw)
    if m_mult:
        prefix, num_s = m_mult.group(1), m_mult.group(2)
        k = float(num_s)
        if not (settings.STRETCH_MULT_MIN <= k <= settings.STRETCH_MULT_MAX):
            raise ValueError(
                f"Множитель должен быть от {settings.STRETCH_MULT_MIN:g} до {settings.STRETCH_MULT_MAX:g} "
                "(например: x1.5, x2, x3)."
            )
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


# ── Fade In / Fade Out Validation & Formatting ────────────────────────────────

DEFAULT_FADE_SEC: float = settings.DEFAULT_FADE_SEC
FADE_STEP_PRESETS: list[float] = list(settings.FADE_STEP_PRESETS)


def format_fade_sec(val: float) -> str:
    v = round(float(val or 0.0), 1)
    if v <= 0.0:
        return "выкл"
    if abs(v - round(v)) < 1e-4:
        return f"{int(round(v))} с"
    return f"{v:g} с"


def format_fade_summary(state: dict[str, Any]) -> str:
    fi = float(state.get("fade_in") or 0.0)
    fo = float(state.get("fade_out") or 0.0)
    if fi <= 0 and fo <= 0:
        return "выкл"
    if fi > 0 and fo > 0:
        return f"↑{format_fade_sec(fi)} · ↓{format_fade_sec(fo)}"
    if fi > 0:
        return f"Появление {format_fade_sec(fi)}"
    return f"Растворение {format_fade_sec(fo)}"


def clamp_fade_pair(fade_in: float, fade_out: float, max_duration: float) -> tuple[float, float]:
    """
    Safety clamp at render time so `fade_in + fade_out <= max_duration`.
    If both exceed `max_duration`, scales them proportionally (preserving ratio).
    """
    dur = max(0.0, float(max_duration))
    fi = max(0.0, float(fade_in or 0.0))
    fo = max(0.0, float(fade_out or 0.0))
    if dur <= 0.05:
        return 0.0, 0.0
    if fi + fo <= dur + 1e-4:
        return min(fi, dur), min(fo, dur)
    if fi > 0 and fo > 0:
        scale = dur / (fi + fo)
        return round(fi * scale, 3), round(fo * scale, 3)
    return min(fi, dur), min(fo, dur)


def validate_single_fade(
    side: str,
    requested: float,
    other_val: float,
    max_duration: float,
) -> float:
    """Validate setting a single side (`in` or `out`) respecting `in + out <= max_duration`."""
    dur = max(0.0, round(float(max_duration), 2))
    other = max(0.0, round(float(other_val or 0.0), 2))
    req = round(float(requested), 1)
    if req < 0:
        raise ValueError("Длительность не может быть отрицательной.")
    if req == 0:
        return 0.0
    if req < settings.MIN_FADE_SEC:
        raise ValueError(f"Минимальная длительность эффекта — {settings.MIN_FADE_SEC:g} с (или 0 для выключения).")
    avail = max(0.0, round(dur - other, 1))
    side_name = "появления" if side == "in" else "растворения"
    other_name = "растворение" if side == "in" else "появление"
    if req > dur + 1e-4:
        raise ValueError(
            f"Длительность {side_name} ({format_fade_sec(req)}) больше длины ролика ({format_fade_sec(dur)})."
        )
    if req > avail + 1e-4:
        if avail < settings.MIN_FADE_SEC:
            raise ValueError(
                f"Нельзя добавить {side_name}: {other_name} уже занимает {format_fade_sec(other)} из {format_fade_sec(dur)}. "
                f"Сначала уменьшите {other_name} (например, до {format_fade_sec(round(dur / 2, 1))}) или выключите его."
            )
        raise ValueError(
            f"Сумма появления и растворения не может превышать длину ролика ({format_fade_sec(dur)}). "
            f"Сейчас {other_name} = {format_fade_sec(other)}, максимум для {side_name} — {format_fade_sec(avail)} "
            f"(или уменьшите {other_name}, например по {format_fade_sec(round(dur / 2, 1))})."
        )
    return req


def parse_single_fade_input(text: str, side: str, other_val: float, max_duration: float) -> float:
    raw = text.strip().lower().replace(",", ".")
    if raw in ("0", "выкл", "нет", "off", "none"):
        return 0.0
    clean = re.sub(r"\s*(с|сек|s|sec)\s*$", "", raw)
    try:
        val = float(clean)
    except ValueError as exc:
        raise ValueError("Введите число в секундах (например: 2, 3.5 или 0 для выключения).") from exc
    return validate_single_fade(side, val, other_val, max_duration)


def parse_combined_fade_input(
    text: str,
    cur_in: float,
    cur_out: float,
    max_duration: float,
) -> tuple[float, float]:
    """
    Parse text input inside Fade / Underwater transition menus:
      - "0" / "выкл" -> (0.0, 0.0)
      - "2 3" / "2, 3" / "2/3" -> (fade_in=2, fade_out=3)
      - "вход 4" / "появление 4" / "in 4" -> (4.0, cur_out)
      - "выход 4" / "растворение 4" / "out 4" -> (cur_in, 4.0)
      - single number "2" -> sets both to 2s if 2+2 <= dur
    """
    raw = text.strip().lower().replace(",", ".")
    if raw in ("0", "выкл", "нет", "off", "none"):
        return 0.0, 0.0

    m_in = re.fullmatch(r"(?:вход|появление|погружение|in)\s+(\d+(?:\.\d+)?)\s*(?:с|сек|s|sec)?", raw)
    if m_in:
        new_in = validate_single_fade("in", float(m_in.group(1)), cur_out, max_duration)
        return new_in, cur_out

    m_out = re.fullmatch(r"(?:выход|растворение|исчезновение|out)\s+(\d+(?:\.\d+)?)\s*(?:с|сек|s|sec)?", raw)
    if m_out:
        new_out = validate_single_fade("out", float(m_out.group(1)), cur_in, max_duration)
        return cur_in, new_out

    m_pair = re.fullmatch(
        r"(\d+(?:\.\d+)?)\s*(?:с|сек|s|sec)?\s*[\s/:-]+\s*(\d+(?:\.\d+)?)\s*(?:с|сек|s|sec)?",
        raw,
    )
    if m_pair:
        fi = round(float(m_pair.group(1)), 1)
        fo = round(float(m_pair.group(2)), 1)
        dur = max(0.0, round(float(max_duration), 2))
        if (0 < fi < settings.MIN_FADE_SEC) or (0 < fo < settings.MIN_FADE_SEC):
            raise ValueError(f"Минимальная длительность эффекта — {settings.MIN_FADE_SEC:g} с (или 0 для выключения).")
        if fi + fo > dur + 1e-4:
            half = format_fade_sec(round(dur / 2, 1))
            raise ValueError(
                f"Сумма {format_fade_sec(fi)} + {format_fade_sec(fo)} = {format_fade_sec(fi + fo)} "
                f"превышает длину ролика ({format_fade_sec(dur)}). "
                f"Если нужны оба эффекта — максимум в сумме {format_fade_sec(dur)} (например по {half}), "
                f"либо оставьте только один эффект до {format_fade_sec(dur)}."
            )
        return fi, fo

    m_one = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:с|сек|s|sec)?", raw)
    if m_one:
        v = round(float(m_one.group(1)), 1)
        dur = max(0.0, round(float(max_duration), 2))
        if 0 < v < settings.MIN_FADE_SEC:
            raise ValueError(f"Минимальная длительность эффекта — {settings.MIN_FADE_SEC:g} с (или 0 для выключения).")
        if v * 2 > dur + 1e-4:
            half = format_fade_sec(round(dur / 2, 1))
            raise ValueError(
                f"По {format_fade_sec(v)} на вход и выход ({format_fade_sec(v * 2)}) "
                f"больше длины ролика ({format_fade_sec(dur)}). "
                f"Для обоих максимум по {half}, либо задайте один: «вход {v:g}» или «выход {v:g}»."
            )
        return v, v

    raise ValueError(
        "Пришлите два числа (например: 2 3), одно число для обоих (например: 2), "
        "либо «вход 4» / «выход 5»."
    )


# ── FFmpeg Video Filtergraph Builders ─────────────────────────────────────────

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
    size: int = settings.CIRCLE_SIZE,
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
        blur_sigma = "18" if bg_mode == "original" else "32"
        return (
            f"[{in_label}]split=2[__bg_in][__fg_in];"
            f"[__bg_in]scale={size}:{size}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={size}:{size},gblur=sigma={blur_sigma}[__bg];"
            f"[__fg_in]scale={size}:{size}:force_original_aspect_ratio=decrease:flags=lanczos[__fg];"
            f"[__bg][__fg]overlay={ox}:{oy},setsar=1[{out_label}]"
        )

    cx, cy = _crop_xy(align)
    return (
        f"[{in_label}]crop=min(iw\\,ih):min(iw\\,ih):{cx}:{cy},"
        f"scale={size}:{size}:flags=lanczos,setsar=1[{out_label}]"
    )


def build_video_scale_filters(
    stretch: str | None,
    *,
    max_dim: int = settings.VIDEO_MAX_DIM,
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

    min_px = settings.SCALE_MIN_PX
    mode, val = spec
    if mode == "aspect":
        r = val
        if r >= 1.0:
            w_expr = f"max({min_px},trunc(min({max_dim},max(iw*sar,ih*{r:.6f}))/2)*2)"
            h_expr = f"max({min_px},trunc(min({max_dim},max(iw*sar,ih*{r:.6f}))/{r:.6f}/2)*2)"
        else:
            inv_r = 1.0 / r
            w_expr = f"max({min_px},trunc(min({max_dim},max(ih,iw*sar*{inv_r:.6f}))*{r:.6f}/2)*2)"
            h_expr = f"max({min_px},trunc(min({max_dim},max(ih,iw*sar*{inv_r:.6f}))/2)*2)"
    elif mode == "width":
        k = val
        s_expr = f"min(1,min({max_dim}/(iw*sar*{k:.6f}),{max_dim}/ih))"
        w_expr = f"max({min_px},trunc(iw*sar*{k:.6f}*{s_expr}/2)*2)"
        h_expr = f"max({min_px},trunc(ih*{s_expr}/2)*2)"
    else:  # height
        k = val
        s_expr = f"min(1,min({max_dim}/(iw*sar),{max_dim}/(ih*{k:.6f})))"
        w_expr = f"max({min_px},trunc(iw*sar*{s_expr}/2)*2)"
        h_expr = f"max({min_px},trunc(ih*{k:.6f}*{s_expr}/2)*2)"

    return [f"scale='{w_expr}':'{h_expr}':flags=lanczos", "setsar=1"]
