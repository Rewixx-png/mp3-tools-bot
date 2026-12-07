"""
Async media inspection (ffprobe), ID3/tag/cover extraction (mutagen),
time interval parsing, and Russian UI formatting helpers.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image
from mutagen import File as MutagenFile
from mutagen.flac import Picture

import settings


@dataclass
class MediaProbe:
    duration: float
    size_bytes: int
    width: int
    height: int
    fps: float
    bitrate_kbps: int
    codec: str
    has_video: bool
    has_audio: bool
    artist: str | None = None
    title: str | None = None


def _parse_fps(raw: str | None) -> float:
    if not raw or raw in ("0/0", "N/A"):
        return 0.0
    if "/" in raw:
        num, den = raw.split("/", 1)
        try:
            d = float(den)
            return float(num) / d if d else 0.0
        except ValueError:
            return 0.0
    try:
        return float(raw)
    except ValueError:
        return 0.0


def _extract_rotation(stream: dict[str, Any]) -> int:
    tags = stream.get("tags") or {}
    if "rotate" in tags:
        try:
            return int(float(tags["rotate"])) % 360
        except ValueError:
            pass
    for sd in stream.get("side_data_list") or []:
        if "rotation" in sd:
            try:
                return int(abs(float(sd["rotation"]))) % 360
            except ValueError:
                pass
    return 0


def _normalize_codec(codec_name: str, fmt_name: str) -> str:
    c = (codec_name or "").lower()
    f = (fmt_name or "").lower()
    if c == "mp3" or "mp3" in f:
        return "MP3"
    if c == "opus":
        return "OPUS"
    if c == "aac":
        return "AAC"
    if c == "flac":
        return "FLAC"
    if c.startswith("pcm"):
        return "WAV"
    if c == "vorbis":
        return "OGG"
    if c:
        return c.upper()
    return "AUDIO"


async def probe_media(path: Path) -> MediaProbe:
    proc = await asyncio.create_subprocess_exec(
        "ffprobe",
        "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {stderr.decode(errors='replace')}")

    info = json.loads(stdout.decode("utf-8", errors="replace"))
    fmt = info.get("format") or {}
    streams = info.get("streams") or []

    v_stream = next((s for s in streams if s.get("codec_type") == "video" and s.get("disposition", {}).get("attached_pic", 0) == 0), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    duration = float(fmt.get("duration") or 0.0)
    if duration <= 0 and v_stream:
        duration = float(v_stream.get("duration") or 0.0)
    if duration <= 0 and a_stream:
        duration = float(a_stream.get("duration") or 0.0)

    size_bytes = path.stat().st_size if path.exists() else int(fmt.get("size") or 0)

    width = 0
    height = 0
    fps = 0.0
    if v_stream:
        width = int(v_stream.get("width") or 0)
        height = int(v_stream.get("height") or 0)
        rot = _extract_rotation(v_stream)
        if rot in (90, 270):
            width, height = height, width
        fps = _parse_fps(v_stream.get("avg_frame_rate")) or _parse_fps(v_stream.get("r_frame_rate"))

    bitrate_raw = None
    if a_stream and a_stream.get("bit_rate"):
        bitrate_raw = a_stream.get("bit_rate")
    elif fmt.get("bit_rate"):
        bitrate_raw = fmt.get("bit_rate")
    bitrate_kbps = int(round(float(bitrate_raw) / 1000.0)) if bitrate_raw else 0

    audio_codec = _normalize_codec(
        a_stream.get("codec_name", "") if a_stream else "",
        fmt.get("format_name", ""),
    )

    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    artist = tags.get("artist") or tags.get("album_artist") or None
    title = tags.get("title") or None

    return MediaProbe(
        duration=max(0.0, duration),
        size_bytes=size_bytes,
        width=width,
        height=height,
        fps=fps,
        bitrate_kbps=bitrate_kbps,
        codec=audio_codec,
        has_video=v_stream is not None,
        has_audio=a_stream is not None,
        artist=artist.strip() if isinstance(artist, str) and artist.strip() else None,
        title=title.strip() if isinstance(title, str) and title.strip() else None,
    )


def extract_audio_tags_and_cover(audio_path: Path, cover_dest: Path) -> tuple[str | None, str | None, Path | None]:
    """Read artist/title and embedded cover art via mutagen (MP3/M4A/FLAC/OGG)."""
    artist: str | None = None
    title: str | None = None
    saved_cover: Path | None = None
    try:
        mf = MutagenFile(str(audio_path))
        if mf is None or not getattr(mf, "tags", None):
            return None, None, None
        tags = mf.tags

        # Artist / Title extraction across ID3, MP4, Vorbis/Opus
        for key in ("TPE1", "\xa9ART", "artist", "ARTIST"):
            val = tags.get(key)
            if val:
                raw = val.text[0] if hasattr(val, "text") and val.text else (val[0] if isinstance(val, list) else str(val))
                if str(raw).strip():
                    artist = str(raw).strip()
                    break
        for key in ("TIT2", "\xa9nam", "title", "TITLE"):
            val = tags.get(key)
            if val:
                raw = val.text[0] if hasattr(val, "text") and val.text else (val[0] if isinstance(val, list) else str(val))
                if str(raw).strip():
                    title = str(raw).strip()
                    break

        img_bytes: bytes | None = None
        # ID3 APIC
        if hasattr(tags, "getall"):
            apics = tags.getall("APIC")
            if apics:
                img_bytes = bytes(apics[0].data)
        # MP4 covr
        if img_bytes is None and "covr" in tags and tags["covr"]:
            img_bytes = bytes(tags["covr"][0])
        # FLAC pictures
        if img_bytes is None and hasattr(mf, "pictures") and mf.pictures:
            img_bytes = bytes(mf.pictures[0].data)
        # Vorbis / Opus metadata_block_picture
        if img_bytes is None and "metadata_block_picture" in tags and tags["metadata_block_picture"]:
            try:
                pic = Picture(base64.b64decode(tags["metadata_block_picture"][0]))
                img_bytes = bytes(pic.data)
            except Exception:
                pass

        if img_bytes:
            im = Image.open(io.BytesIO(img_bytes)).convert("RGB")
            im.thumbnail((settings.COVER_MAX_DIM, settings.COVER_MAX_DIM), Image.Resampling.LANCZOS)
            cover_dest.parent.mkdir(parents=True, exist_ok=True)
            im.save(cover_dest, format="JPEG", quality=90)
            saved_cover = cover_dest
    except Exception:
        pass
    return artist, title, saved_cover


# ── Formatting & Parsing Helpers ──────────────────────────────────────────────

def format_duration(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def format_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} Б"
    kb = size_bytes / 1024.0
    if kb < 1024:
        return f"{int(round(kb))} КБ"
    mb = kb / 1024.0
    if mb < 100:
        return f"{mb:.1f} МБ"
    return f"{int(round(mb))} МБ"


def format_audio_meta(size_bytes: int, codec: str, bitrate_kbps: int) -> str:
    size_str = format_size(size_bytes)
    c = codec or "AUDIO"
    if c == "OPUS" or bitrate_kbps <= 0:
        return f"{size_str} · {c}"
    return f"{size_str} · {c} {bitrate_kbps} кбит/с"


def _parse_timestamp(token: str) -> float:
    token = token.strip().replace(",", ".")
    parts = token.split(":")
    if len(parts) == 1:
        val = float(parts[0])
        if val < 0:
            raise ValueError("negative")
        return val
    if len(parts) == 2:
        m = int(parts[0])
        s = float(parts[1])
        if m < 0 or s < 0 or s >= 60:
            raise ValueError("bad mm:ss")
        return m * 60 + s
    if len(parts) == 3:
        h = int(parts[0])
        m = int(parts[1])
        s = float(parts[2])
        if h < 0 or m < 0 or m >= 60 or s < 0 or s >= 60:
            raise ValueError("bad hh:mm:ss")
        return h * 3600 + m * 60 + s
    raise ValueError("too many parts")


def parse_time_interval(raw: str, max_duration: float) -> tuple[float, float]:
    """
    Parse user-entered trim interval like `0:05-0:20`, `5 - 20`, `0:05–1:00`, `10-`.
    Returns `(start_sec, end_sec)`.
    """
    cleaned = raw.strip()
    parts = re.split(r"\s*[-–—]\s*", cleaned, maxsplit=1)
    if len(parts) != 2:
        raise ValueError("Укажите интервал через дефис, например: 0:05-0:20")
    try:
        start = _parse_timestamp(parts[0]) if parts[0] else 0.0
        end = _parse_timestamp(parts[1]) if parts[1] else max_duration
    except ValueError:
        raise ValueError("Не удалось распознать время. Пример: 0:05-0:20 или 5-30")

    if max_duration > 0:
        end = min(end, max_duration)
    if start >= end:
        raise ValueError("Начало интервала должно быть меньше конца.")
    if end - start < settings.MIN_TRIM_DURATION_SEC:
        raise ValueError(f"Слишком короткий фрагмент (минимум {settings.MIN_TRIM_DURATION_SEC:g} сек).")
    return round(start, 2), round(end, 2)
