"""
Audio DSP presets, Bassboost Studio (6 acoustic styles + fine tuning),
Underwater effect (time-ranged cosine wet/dry crossfade), Mastering, Slowed+Reverb,
8D audio, Speed/Pitch, and unified FFmpeg audio filtergraph builder.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import settings
from .video_filters import Preset, clamp_fade_pair, format_fade_sec


# ── Speed Presets & Video Sound Modes ─────────────────────────────────────────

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
        level = max(settings.BASSBOOST_MIN, min(settings.BASSBOOST_MAX, level))
    style_key = str(state.get("bb_style") or "clean")
    spec = BASSBOOST_STYLE_MAP.get(style_key, BASSBOOST_STYLES[0])
    freq_raw = state.get("bb_freq")
    freq = (
        max(settings.BASSBOOST_FREQ_MIN, min(settings.BASSBOOST_FREQ_MAX, int(freq_raw)))
        if freq_raw is not None
        else spec.default_freq
    )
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
        state["bassboost"] = settings.BASSBOOST_DEFAULT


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
    Parse manual text input in Bassboost submenu:
      - "450" or "450%" -> (level=450, freq=None)
      - "60hz" / "60 гц" -> (level=None, freq=60)
      - "450 60hz" / "60гц 450%" -> (level=450, freq=60)
      - "0" / "выкл" / "off" -> (level=0, freq=None)
    """
    raw = text.strip().lower()
    if raw in ("0", "выкл", "нет", "off", "none"):
        return 0, None

    bmin, bmax = settings.BASSBOOST_MIN, settings.BASSBOOST_MAX
    fmin, fmax = settings.BASSBOOST_FREQ_MIN, settings.BASSBOOST_FREQ_MAX
    level: int | None = None
    freq: int | None = None
    tokens = re.findall(r"\d+\s*(?:%|hz|гц)?", raw)
    if not tokens:
        raise ValueError(
            f"Введите силу от {bmin} до {bmax} (например: 450) или частоту (например: 60hz), "
            "либо оба значения: 450 60hz."
        )

    for tok in tokens:
        m = re.fullmatch(r"(\d+)\s*(%|hz|гц)?", tok.strip())
        if not m:
            continue
        val = int(m.group(1))
        unit = m.group(2) or ""
        if unit in ("hz", "гц"):
            if not (fmin <= val <= fmax):
                raise ValueError(f"Частота должна быть от {fmin} до {fmax} Гц (например: 60hz).")
            freq = val
        elif unit == "%":
            if val == 0:
                level = 0
            elif bmin <= val <= bmax:
                level = val
            else:
                raise ValueError(f"Сила бассбуста должна быть от {bmin} до {bmax}% (или 0 для выключения).")
        else:
            if level is None and (val == 0 or bmin <= val <= bmax):
                level = val
            elif freq is None and fmin <= val <= fmax:
                freq = val
            else:
                raise ValueError(
                    f"Введите силу {bmin}–{bmax}% или частоту {fmin}–{fmax} Гц (например: 450 или 60hz)."
                )

    if level is None and freq is None:
        raise ValueError(f"Введите силу {bmin}–{bmax}% (например: 450) или частоту {fmin}–{fmax} Гц (например: 60hz).")
    return level, freq


def parse_bassboost_freq(text: str) -> int:
    fmin, fmax = settings.BASSBOOST_FREQ_MIN, settings.BASSBOOST_FREQ_MAX
    clean = re.sub(r"\s*(hz|гц)\s*$", "", text.strip().lower())
    if not clean.isdigit() or not (fmin <= int(clean) <= fmax):
        raise ValueError(f"Введите частоту от {fmin} до {fmax} Гц (например: 65).")
    return int(clean)


# ── Audio Editor Effects (Mastering, Slowed+Reverb, 8D, Underwater) ───────────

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

_SR = settings.AUDIO_SAMPLE_RATE
SLOWED_OPTIONS: list[Preset] = [
    Preset("none", "выкл", ""),
    Preset("light", "Лёгкий", f"aresample={_SR},asetrate={_SR}*0.92,aresample={_SR},aecho=0.8:0.88:45:0.25"),
    Preset("classic", "Классика", f"aresample={_SR},asetrate={_SR}*0.85,aresample={_SR},aecho=0.8:0.88:60|95:0.35|0.25"),
    Preset("deep", "Глубокий", f"aresample={_SR},asetrate={_SR}*0.76,aresample={_SR},aecho=0.8:0.9:75|125:0.42|0.28"),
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

UNDERWATER_OPTIONS: list[Preset] = [
    Preset("none", "выкл", ""),
    Preset(
        "light",
        "💧 Лёгкий",
        "highpass=f=32:p=2,lowpass=f=950:p=2:w=0.707,lowpass=f=1350:p=2:w=0.707,"
        "equalizer=f=160:t=q:w=1.0:g=2.5,aecho=0.80:0.75:26|48:0.18|0.11,volume=1.35",
    ),
    Preset(
        "classic",
        "🌊 Классика",
        "highpass=f=32:p=2,lowpass=f=580:p=2:w=0.707,lowpass=f=820:p=2:w=0.707,"
        "equalizer=f=150:t=q:w=0.9:g=3.2,equalizer=f=340:t=q:w=1.2:g=1.2,"
        "aecho=0.80:0.75:32|62:0.24|0.16,volume=1.55",
    ),
    Preset(
        "deep",
        "🫧 Глубокий",
        "highpass=f=30:p=2,lowpass=f=360:p=2:w=0.707,lowpass=f=520:p=2:w=0.707,"
        "equalizer=f=120:t=q:w=0.85:g=4.0,"
        "aecho=0.80:0.75:40|78|118:0.28|0.18|0.11,volume=1.75",
    ),
]
UNDERWATER_MAP = {p.key: p for p in UNDERWATER_OPTIONS}
UNDERWATER_SHORT_LABELS: dict[str, str] = {
    "none": "выкл",
    "light": "Лёгкий",
    "classic": "Классика",
    "deep": "Глубокий",
}


@dataclass(frozen=True)
class UnderwaterConfig:
    mode: str = "none"
    start: float | None = None
    end: float | None = None
    fade_in: float = 0.0
    fade_out: float = 0.0


def get_underwater_config(state: dict[str, Any]) -> UnderwaterConfig:
    mode = str(state.get("underwater") or "none")
    if mode not in UNDERWATER_MAP:
        mode = "none"
    s_raw = state.get("uw_start")
    e_raw = state.get("uw_end")
    start = max(0.0, float(s_raw)) if s_raw is not None else None
    end = max(0.0, float(e_raw)) if e_raw is not None else None
    fi = max(0.0, float(state.get("uw_fade_in") or 0.0))
    fo = max(0.0, float(state.get("uw_fade_out") or 0.0))
    return UnderwaterConfig(mode=mode, start=start, end=end, fade_in=fi, fade_out=fo)


def underwater_segment_duration(cfg: UnderwaterConfig, total_duration: float) -> float:
    """Duration of the active underwater interval inside `total_duration`."""
    min_seg = settings.MIN_TRIM_DURATION_SEC
    dur = max(min_seg, float(total_duration or 0.0))
    s = max(0.0, cfg.start or 0.0)
    e = min(dur, cfg.end) if cfg.end is not None else dur
    if e <= s:
        return dur
    return max(min_seg, round(e - s, 2))


def format_underwater_btn(state: dict[str, Any]) -> str:
    cfg = get_underwater_config(state)
    if cfg.mode == "none":
        return "выкл"
    lbl = UNDERWATER_SHORT_LABELS.get(cfg.mode, cfg.mode)
    extras: list[str] = []
    if cfg.start is not None or cfg.end is not None:
        s_m, s_s = divmod(int(round(cfg.start or 0.0)), 60)
        if cfg.end is not None:
            e_m, e_s = divmod(int(round(cfg.end)), 60)
            extras.append(f"{s_m}:{s_s:02d}–{e_m}:{e_s:02d}")
        else:
            extras.append(f"с {s_m}:{s_s:02d}")
    if cfg.fade_in > 0 and cfg.fade_out > 0:
        extras.append(f"↑{format_fade_sec(cfg.fade_in)}↓{format_fade_sec(cfg.fade_out)}")
    elif cfg.fade_in > 0:
        extras.append(f"↑{format_fade_sec(cfg.fade_in)}")
    elif cfg.fade_out > 0:
        extras.append(f"↓{format_fade_sec(cfg.fade_out)}")
    return f"{lbl} ({' '.join(extras)})" if extras else lbl


def _build_underwater_wet_expr(start: float, end: float, fade_in: float, fade_out: float) -> str:
    """Continuous cosine S-curve wet-mix expression w(t) in [0, 1] for FFmpeg `volume`."""
    t_in_end = start + fade_in
    t_out_start = max(t_in_end, end - fade_out)

    expr = "0"
    if fade_out > 1e-4:
        expr = f"if(lt(t,{end:.3f}),0.5*(1-cos(PI*({end:.3f}-t)/{fade_out:.3f})),{expr})"
    if t_out_start > t_in_end + 1e-4:
        expr = f"if(lt(t,{t_out_start:.3f}),1,{expr})"
    elif fade_out <= 1e-4 and end > t_in_end + 1e-4:
        expr = f"if(lt(t,{end:.3f}),1,{expr})"
    if fade_in > 1e-4:
        expr = f"if(lt(t,{t_in_end:.3f}),0.5*(1-cos(PI*(t-{start:.3f})/{fade_in:.3f})),{expr})"
    if start > 1e-4:
        expr = f"if(lt(t,{start:.3f}),0,{expr})"
    return expr


# ── FFmpeg Audio Filtergraph Builders ─────────────────────────────────────────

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
    """Build FFmpeg audio filter chain for Bassboost (6 styles + fine DSP tuning)."""
    if cfg is None:
        cfg = get_bassboost_config({"bassboost": level})
    if not cfg.level or cfg.level <= 0:
        return ""

    bmin, bmax = settings.BASSBOOST_MIN, settings.BASSBOOST_MAX
    clamped = max(bmin, min(bmax, int(cfg.level)))
    t = (clamped - bmin) / max(1.0, float(bmax - bmin))
    freq = max(settings.BASSBOOST_FREQ_MIN, min(settings.BASSBOOST_FREQ_MAX, int(cfg.freq)))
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


def build_audio_filtergraph(
    in_label: str,
    out_label: str,
    *,
    speed: float = 1.0,
    speed_pitch: bool = False,
    bassboost: int = 0,
    bassboost_cfg: BassboostConfig | None = None,
    underwater: str = "none",
    underwater_cfg: UnderwaterConfig | None = None,
    expected_duration: float | None = None,
    mastering: str = "none",
    slowed: str = "none",
    audio_8d: str = "none",
    volume: float = 1.0,
    post_filters: list[str] | None = None,
) -> str | None:
    """
    Build a complete FFmpeg `filter_complex` audio segment `[in_label]...[out_label]`.
    Supports linear chains and dynamic time-ranged / crossfaded Underwater wet-dry mixing.
    Returns `None` if no filters are needed.
    """
    uw_cfg = underwater_cfg or UnderwaterConfig(mode=underwater)
    uw_preset = UNDERWATER_MAP.get(uw_cfg.mode)
    uw_active = bool(uw_preset and uw_preset.ffmpeg_expr)

    pre: list[str] = []
    if abs(volume - 1.0) > 1e-4:
        pre.append(f"volume={volume:.2f}")
    if abs(speed - 1.0) > 1e-4:
        if speed_pitch:
            sr = settings.AUDIO_SAMPLE_RATE
            pre.append(f"aresample={sr},asetrate={sr}*{speed:.4f},aresample={sr}")
        else:
            pre.extend(_atempo_chain(speed))
    slw = SLOWED_MAP.get(slowed)
    if slw and slw.ffmpeg_expr:
        pre.append(slw.ffmpeg_expr)
    bb = build_bassboost_filter(bassboost, cfg=bassboost_cfg)
    if bb:
        pre.append(bb)

    post: list[str] = []
    mst = MASTERING_MAP.get(mastering)
    if mst and mst.ffmpeg_expr:
        post.append(mst.ffmpeg_expr)
    eff8d = AUDIO_8D_MAP.get(audio_8d)
    if eff8d and eff8d.ffmpeg_expr:
        post.append(eff8d.ffmpeg_expr)
    if post_filters:
        post.extend(post_filters)

    needs_dynamic_uw = uw_active and (
        uw_cfg.start is not None
        or uw_cfg.end is not None
        or uw_cfg.fade_in > 0.0
        or uw_cfg.fade_out > 0.0
    )

    if needs_dynamic_uw:
        dur = max(settings.MIN_TRIM_DURATION_SEC, float(expected_duration or 60.0))
        start = max(0.0, float(uw_cfg.start or 0.0))
        end = min(dur, float(uw_cfg.end)) if uw_cfg.end is not None else dur
        if end > start + 0.05:
            seg_len = end - start
            fi, fo = clamp_fade_pair(uw_cfg.fade_in, uw_cfg.fade_out, seg_len)
            ac = settings.UNDERWATER_ANTICLICK_SEC
            if start > 0.01 and fi <= 1e-4:
                fi = min(ac, seg_len / 4.0)
            if end < dur - 0.01 and fo <= 1e-4:
                fo = min(ac, seg_len / 4.0)
            wet_expr = _build_underwater_wet_expr(start, end, fi, fo)
            dry_expr = f"1-({wet_expr})"

            parts: list[str] = []
            pre_chain = [*pre, "asetpts=PTS-STARTPTS", "asplit=2"]
            parts.append(f"[{in_label}]{','.join(pre_chain)}[__uw_dry][__uw_wet_in]")
            parts.append(f"[__uw_wet_in]{uw_preset.ffmpeg_expr}[__uw_wet]")
            parts.append(f"[__uw_dry]volume='{dry_expr}':eval=frame[__uw_dry_g]")
            parts.append(f"[__uw_wet]volume='{wet_expr}':eval=frame[__uw_wet_g]")
            mix_post = ["amix=inputs=2:duration=first:dropout_transition=0:normalize=0", "alimiter=limit=0.95", *post]
            parts.append(f"[__uw_dry_g][__uw_wet_g]{','.join(mix_post)}[{out_label}]")
            return ";".join(parts)

    linear: list[str] = list(pre)
    if uw_active and not needs_dynamic_uw:
        linear.append(f"{uw_preset.ffmpeg_expr},alimiter=limit=0.95")
    linear.extend(post)
    if not linear:
        return None
    return f"[{in_label}]{','.join(linear)}[{out_label}]"
