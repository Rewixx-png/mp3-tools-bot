"""
Fast preview image generator (rectangular & circular-masked video frames,
Telegram thumbnails) using FFmpeg + Pillow.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from PIL import Image, ImageDraw

import settings
from .filters import build_circle_graph, build_video_scale_filters, build_video_transform_list


def apply_circle_mask(src_img: Path, dest_jpg: Path, size: int = settings.CIRCLE_SIZE) -> Path:
    """
    Mask a square image into a crisp antialiased circle on a clean white canvas
    (matches Telegram's RichBlockPhoto circle preview aesthetic).
    """
    im = Image.open(src_img).convert("RGB")
    if im.size != (size, size):
        im = im.resize((size, size), Image.Resampling.LANCZOS)

    # 2x supersampled circular alpha mask for silky edges
    ss = size * 2
    mask = Image.new("L", (ss, ss), 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((2, 2, ss - 3, ss - 3), fill=255)
    mask = mask.resize((size, size), Image.Resampling.LANCZOS)

    bg = Image.new("RGB", (size, size), (255, 255, 255))
    bg.paste(im, (0, 0), mask)
    dest_jpg.parent.mkdir(parents=True, exist_ok=True)
    bg.save(dest_jpg, format="JPEG", quality=88, optimize=True)
    return dest_jpg


def make_telegram_thumbnail(src_img: Path, dest_jpg: Path, max_dim: int = settings.THUMBNAIL_MAX_DIM) -> Path:
    """Create a Telegram-compliant JPEG thumbnail (<= max_dim, < THUMBNAIL_MAX_BYTES)."""
    im = Image.open(src_img).convert("RGB")
    im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
    dest_jpg.parent.mkdir(parents=True, exist_ok=True)
    for q in settings.THUMBNAIL_QUALITIES:
        im.save(dest_jpg, format="JPEG", quality=q, optimize=True)
        if dest_jpg.stat().st_size <= settings.THUMBNAIL_MAX_BYTES:
            break
    return dest_jpg


async def generate_video_preview_image(
    source_path: Path,
    dest_jpg: Path,
    *,
    duration: float,
    fmt: str,
    rotation: int = 0,
    mirror: bool = False,
    vfilter: str = "none",
    circle_fit: str = "crop",
    circle_align: str = "center",
    circle_bg: str = "original",
    video_stretch: str = "none",
    trim_start: float = 0.0,
) -> Path:
    """
    Extract a single video frame with all current visual edits applied.
    If `fmt == "circle"`, renders the exact circle layout & masks into a circle.
    """
    dest_jpg.parent.mkdir(parents=True, exist_ok=True)
    raw_frame = dest_jpg.with_suffix(".raw.jpg")

    # Grab frame slightly after trim_start to avoid black fade-in frames
    seek = trim_start
    if duration > 1.0 and trim_start == 0.0:
        seek = min(duration * 0.15, 2.0)

    transforms = build_video_transform_list(rotation, mirror, vfilter)

    if fmt == "circle":
        chain: list[str] = []
        if transforms:
            chain.append(f"[0:v]{','.join(transforms)}[tr]")
            in_lbl = "tr"
        else:
            in_lbl = "0:v"
        chain.append(
            build_circle_graph(
                in_lbl,
                "out",
                size=settings.CIRCLE_SIZE,
                fit_mode=circle_fit,
                align=circle_align,
                bg_mode=circle_bg,
            )
        )
        cmd = [
            "ffmpeg", "-y",
            "-ss", f"{seek:.2f}",
            "-i", str(source_path),
            "-filter_complex", ";".join(chain),
            "-map", "[out]",
            "-frames:v", "1",
            "-q:v", "3",
            str(raw_frame),
        ]
    else:
        vf_list = list(transforms)
        vf_list.extend(build_video_scale_filters(video_stretch, max_dim=settings.PREVIEW_IMAGE_MAX_DIM, ensure_even=False))
        cmd = [
            "ffmpeg", "-y",
            "-ss", f"{seek:.2f}",
            "-i", str(source_path),
            "-vf", ",".join(vf_list),
            "-frames:v", "1",
            "-q:v", "3",
            str(raw_frame),
        ]

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()

    # Fallback to timestamp 0 if seek overshot short/variable-fps video
    if proc.returncode != 0 or not raw_frame.exists():
        cmd_fallback = [c if c != f"{seek:.2f}" else "0" for c in cmd]
        proc2 = await asyncio.create_subprocess_exec(
            *cmd_fallback,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr2 = await proc2.communicate()
        if proc2.returncode != 0 or not raw_frame.exists():
            raise RuntimeError(
                f"Preview extraction failed: {(stderr2 or stderr).decode(errors='replace')[-400:]}"
            )

    if fmt == "circle":
        apply_circle_mask(raw_frame, dest_jpg, size=settings.CIRCLE_SIZE)
        raw_frame.unlink(missing_ok=True)
    else:
        raw_frame.replace(dest_jpg)
    return dest_jpg
