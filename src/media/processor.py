"""
Full async FFmpeg + Mutagen rendering pipelines for:
  - Video Editor: circle (video_note), video, gif (muted H.264 animation), voice (OGG Opus), mp3
  - Audio Editor: audio (MP3 with ID3 tags + cover art), voice (OGG Opus)
  - Fast 5-second motion preview clip for `👁 Превью`
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mutagen.id3 import APIC, ID3, TIT2, TPE1, ID3NoHeaderError

import settings
from .filters import (
    SLOWED_SPEED_MULT,
    VIDEO_SOUND_VOLUME,
    build_audio_filtergraph,
    build_circle_graph,
    build_video_scale_filters,
    build_video_transform_list,
    clamp_fade_pair,
    get_bassboost_config,
    get_underwater_config,
)
from .outros import OutroManager
from .preview import make_telegram_thumbnail
from .probe import probe_media


@dataclass
class RenderResult:
    path: Path
    duration: int
    width: int = 0
    height: int = 0
    thumbnail_path: Path | None = None


@dataclass
class RenderProgress:
    stage: str
    percent: float | None = None
    current_sec: float | None = None
    total_sec: float | None = None
    speed_x: float | None = None
    fps: float | None = None
    size_bytes: int | None = None
    eta_sec: float | None = None
    force: bool = False


ProgressCallback = Callable[[RenderProgress], Awaitable[None]]


def _parse_ffmpeg_time_sec(data: dict[str, str]) -> float | None:
    for key in ("out_time_us", "out_time_ms"):
        raw = (data.get(key) or "").strip()
        if raw and raw != "N/A":
            try:
                val = int(raw)
                if val >= 0:
                    return val / 1_000_000.0
            except ValueError:
                pass
    raw_t = (data.get("out_time") or "").strip()
    if raw_t and raw_t != "N/A" and ":" in raw_t:
        parts = raw_t.split(":")
        if len(parts) == 3:
            try:
                return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
            except ValueError:
                pass
    return None


async def _run_ffmpeg(cmd: list[str], label: str) -> None:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        tail = stderr.decode("utf-8", errors="replace")[-800:]
        raise RuntimeError(f"FFmpeg failed ({label}):\n{tail}")


async def _run_ffmpeg_with_progress(
    cmd: list[str],
    label: str,
    *,
    stage: str,
    expected_duration: float | None = None,
    pct_start: float = 0.0,
    pct_end: float = 100.0,
    on_progress: ProgressCallback | None = None,
) -> None:
    if on_progress is None:
        await _run_ffmpeg(cmd, label)
        return

    prog_cmd = [cmd[0], "-y", "-progress", "pipe:1", "-nostats", *(cmd[2:] if len(cmd) > 1 and cmd[1] == "-y" else cmd[1:])]
    await on_progress(
        RenderProgress(
            stage=stage,
            percent=pct_start,
            current_sec=0.0 if expected_duration else None,
            total_sec=expected_duration,
            force=True,
        )
    )

    proc = await asyncio.create_subprocess_exec(
        *prog_cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stderr_buf = bytearray()

    async def _drain_stderr() -> None:
        assert proc.stderr is not None
        while True:
            chunk = await proc.stderr.read(4096)
            if not chunk:
                break
            stderr_buf.extend(chunk)
            if len(stderr_buf) > 8192:
                del stderr_buf[:-4096]

    async def _read_progress() -> None:
        assert proc.stdout is not None
        cur: dict[str, str] = {}
        while True:
            raw_line = await proc.stdout.readline()
            if not raw_line:
                break
            line = raw_line.decode("utf-8", errors="replace").strip()
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip()
            cur[k] = v
            if k == "progress":
                is_end = v == "end"
                out_sec = _parse_ffmpeg_time_sec(cur)
                size_bytes: int | None = None
                raw_sz = cur.get("total_size", "")
                if raw_sz.isdigit():
                    size_bytes = int(raw_sz)
                speed_x: float | None = None
                raw_spd = cur.get("speed", "").rstrip("x").strip()
                if raw_spd and raw_spd != "N/A":
                    try:
                        sv = float(raw_spd)
                        if sv > 0:
                            speed_x = sv
                    except ValueError:
                        pass
                fps: float | None = None
                raw_fps = cur.get("fps", "").strip()
                if raw_fps and raw_fps != "N/A":
                    try:
                        fv = float(raw_fps)
                        if fv > 0:
                            fps = fv
                    except ValueError:
                        pass

                frac: float | None = None
                eta_sec: float | None = None
                if is_end:
                    frac = 1.0
                    eta_sec = 0.0
                    if expected_duration and (out_sec is None or out_sec < expected_duration):
                        out_sec = expected_duration
                elif expected_duration and expected_duration > 0 and out_sec is not None:
                    frac = max(0.0, min(0.99, out_sec / expected_duration))
                    if speed_x and speed_x > 0.01:
                        eta_sec = max(0.0, (expected_duration - out_sec) / speed_x)

                pct = (pct_start + frac * (pct_end - pct_start)) if frac is not None else None
                await on_progress(
                    RenderProgress(
                        stage=stage,
                        percent=pct,
                        current_sec=out_sec,
                        total_sec=expected_duration,
                        speed_x=speed_x,
                        fps=fps,
                        size_bytes=size_bytes,
                        eta_sec=eta_sec,
                        force=is_end,
                    )
                )
                cur.clear()

    await asyncio.gather(_read_progress(), _drain_stderr())
    await proc.wait()
    if proc.returncode != 0:
        tail = stderr_buf.decode("utf-8", errors="replace")[-800:]
        raise RuntimeError(f"FFmpeg failed ({label}):\n{tail}")


def _embed_mp3_tags(
    mp3_path: Path,
    *,
    artist: str | None,
    title: str | None,
    cover_path: Path | None,
) -> None:
    try:
        tags = ID3(str(mp3_path))
    except ID3NoHeaderError:
        tags = ID3()

    if artist:
        tags.delall("TPE1")
        tags.add(TPE1(encoding=3, text=artist))
    if title:
        tags.delall("TIT2")
        tags.add(TIT2(encoding=3, text=title))
    if cover_path and cover_path.exists():
        tags.delall("APIC")
        mime = "image/png" if cover_path.suffix.lower() == ".png" else "image/jpeg"
        tags.add(
            APIC(
                encoding=3,
                mime=mime,
                type=3,
                desc="Cover",
                data=cover_path.read_bytes(),
            )
        )
    tags.save(str(mp3_path), v2_version=3)


def _compute_trim(
    duration: float,
    trim_start: float | None,
    trim_end: float | None,
    *,
    speed: float = 1.0,
    max_output_sec: float | None = None,
) -> tuple[float, float | None]:
    """Return `(ss, t)` input slice respecting optional `max_output_sec` after speed."""
    ss = max(0.0, float(trim_start or 0.0))
    if trim_end is not None and trim_end > ss:
        raw_len = trim_end - ss
    elif duration > 0:
        raw_len = max(0.5, duration - ss)
    else:
        raw_len = None

    if max_output_sec is not None:
        max_raw = max_output_sec * max(0.25, speed)
        if raw_len is None or raw_len > max_raw:
            raw_len = max_raw
    return ss, raw_len


async def render_audio(
    source_path: Path,
    work_dir: Path,
    *,
    duration: float,
    state: dict[str, Any],
    on_progress: ProgressCallback | None = None,
) -> RenderResult:
    """Render Audio Editor output (either MP3 or OGG Opus voice)."""
    work_dir.mkdir(parents=True, exist_ok=True)
    fmt = state.get("format", "audio")
    speed = float(state.get("speed", 1.0))
    speed_pitch = bool(state.get("speed_pitch", False))
    bassboost_cfg = get_bassboost_config(state)
    underwater_cfg = get_underwater_config(state)
    mastering = str(state.get("mastering", "none"))
    slowed = str(state.get("slowed", "none"))
    audio_8d = str(state.get("audio_8d", "none"))
    trim_start = state.get("trim_start")
    trim_end = state.get("trim_end")

    ss, raw_len = _compute_trim(duration, trim_start, trim_end)
    expected_out_dur = estimate_effective_duration(duration, state, is_audio=True) or None

    cmd = ["ffmpeg", "-y"]
    if ss > 0:
        cmd += ["-ss", f"{ss:.2f}"]
    if raw_len is not None:
        cmd += ["-t", f"{raw_len:.2f}"]
    cmd += ["-i", str(source_path)]

    af_graph = build_audio_filtergraph(
        "0:a",
        "aout",
        speed=speed,
        speed_pitch=speed_pitch,
        bassboost_cfg=bassboost_cfg,
        underwater_cfg=underwater_cfg,
        expected_duration=expected_out_dur,
        mastering=mastering,
        slowed=slowed,
        audio_8d=audio_8d,
    )
    if af_graph:
        cmd += ["-filter_complex", af_graph, "-map", "[aout]"]

    if fmt == "voice":
        out_path = work_dir / "voice.ogg"
        # Preserve stereo if 8D, slowed+reverb, or underwater is active; otherwise mono 48kHz Opus
        channels = "2" if (audio_8d != "none" or slowed != "none" or underwater_cfg.mode != "none") else "1"
        cmd += [
            "-vn",
            "-c:a", "libopus",
            "-b:a", settings.OPUS_STEREO_BITRATE if channels == "2" else settings.OPUS_MONO_BITRATE,
            "-ar", str(settings.OPUS_SAMPLE_RATE),
            "-ac", channels,
            "-application", "audio",
            str(out_path),
        ]
        await _run_ffmpeg_with_progress(
            cmd,
            "audio->voice",
            stage="🎤 Кодирование голосового (Opus)",
            expected_duration=expected_out_dur,
            pct_start=4.0,
            pct_end=94.0,
            on_progress=on_progress,
        )
        pr = await probe_media(out_path)
        return RenderResult(path=out_path, duration=max(1, int(round(pr.duration))))

    # Output: MP3 with ID3 tags + cover art
    out_path = work_dir / "track.mp3"
    cmd += [
        "-vn",
        "-c:a", "libmp3lame",
        "-b:a", settings.MP3_BITRATE,
        "-ar", str(settings.AUDIO_SAMPLE_RATE),
        "-ac", "2",
        str(out_path),
    ]
    await _run_ffmpeg_with_progress(
        cmd,
        "audio->mp3",
        stage=f"🎵 Кодирование MP3 ({settings.MP3_BITRATE})",
        expected_duration=expected_out_dur,
        pct_start=4.0,
        pct_end=90.0,
        on_progress=on_progress,
    )

    if on_progress:
        await on_progress(
            RenderProgress(
                stage="🏷 Запись ID3-тегов и обложки",
                percent=93.0,
                size_bytes=out_path.stat().st_size if out_path.exists() else None,
                force=True,
            )
        )

    artist = state.get("artist")
    title = state.get("title")
    cover_raw = state.get("cover_path")
    cover_path = Path(cover_raw) if cover_raw and Path(cover_raw).exists() else None
    _embed_mp3_tags(out_path, artist=artist, title=title, cover_path=cover_path)

    thumb_path = None
    if cover_path:
        thumb_path = make_telegram_thumbnail(cover_path, work_dir / "thumb.jpg")

    pr = await probe_media(out_path)
    return RenderResult(
        path=out_path,
        duration=max(1, int(round(pr.duration))),
        thumbnail_path=thumb_path,
    )


async def render_video(
    source_path: Path,
    work_dir: Path,
    *,
    duration: float,
    has_audio: bool,
    state: dict[str, Any],
    outros: OutroManager,
    preview_only: bool = False,
    on_progress: ProgressCallback | None = None,
) -> RenderResult:
    """
    Render Video Editor output into one of:
      - `circle` (512x512 H.264/AAC video note, <=60s)
      - `video`  (H.264/AAC mp4, faststart, optional outro)
      - `gif`    (muted H.264 mp4 animation, <=30s, max 720px, <=30fps)
      - `voice`  (OGG Opus voice extracted from video)
      - `mp3`    (MP3 audio extracted from video)
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    fmt = state.get("format", "circle")
    speed = float(state.get("speed", 1.0))
    speed_pitch = bool(state.get("speed_pitch", False))
    rotation = int(state.get("rotation", 0))
    mirror = bool(state.get("mirror", False))
    vfilter = str(state.get("vfilter", "none"))
    outro_slug = state.get("outro")
    sound_mode = str(state.get("sound_mode", "original"))
    replace_audio_raw = state.get("replace_audio_path")
    replace_audio = Path(replace_audio_raw) if replace_audio_raw and Path(replace_audio_raw).exists() else None
    bassboost_cfg = get_bassboost_config(state)
    underwater_cfg = get_underwater_config(state)
    circle_fit = str(state.get("circle_fit", "crop"))
    circle_align = str(state.get("circle_align", "center"))
    circle_bg = str(state.get("circle_bg", "original"))
    video_stretch = str(state.get("video_stretch", "none"))
    fade_in_raw = float(state.get("fade_in") or 0.0)
    fade_out_raw = float(state.get("fade_out") or 0.0)
    fade_audio = bool(state.get("fade_audio", True))
    trim_start = state.get("trim_start")
    trim_end = state.get("trim_end")

    # ── Audio-only export from video (voice / mp3) ────────────────────────────
    if fmt in ("voice", "mp3"):
        audio_input = replace_audio if (sound_mode == "replace" and replace_audio) else source_path
        if audio_input == source_path and (not has_audio or sound_mode == "mute"):
            raise RuntimeError("В этом видео нет звуковой дорожки (или звук отключён).")
        ss, raw_len = _compute_trim(duration, trim_start, trim_end)
        cmd = ["ffmpeg", "-y"]
        if ss > 0 and audio_input == source_path:
            cmd += ["-ss", f"{ss:.2f}"]
        if raw_len is not None:
            cmd += ["-t", f"{raw_len:.2f}"]
        cmd += ["-i", str(audio_input)]
        vol = VIDEO_SOUND_VOLUME.get(sound_mode, 1.0)
        expected_aud_dur = estimate_effective_duration(duration, state, is_audio=False) or None
        af_graph = build_audio_filtergraph(
            "0:a",
            "aout",
            speed=speed,
            speed_pitch=speed_pitch,
            bassboost_cfg=bassboost_cfg,
            underwater_cfg=underwater_cfg,
            expected_duration=expected_aud_dur,
            volume=vol,
        )
        if af_graph:
            cmd += ["-filter_complex", af_graph, "-map", "[aout]"]
        if fmt == "voice":
            out_path = work_dir / "video_voice.ogg"
            channels = "2" if underwater_cfg.mode != "none" else "1"
            cmd += [
                "-vn", "-c:a", "libopus",
                "-b:a", settings.OPUS_STEREO_BITRATE if channels == "2" else settings.OPUS_MONO_BITRATE,
                "-ar", str(settings.OPUS_SAMPLE_RATE), "-ac", channels, str(out_path),
            ]
            await _run_ffmpeg_with_progress(
                cmd,
                "video->voice",
                stage="🎤 Извлечение голосового (Opus)",
                expected_duration=expected_aud_dur,
                pct_start=4.0,
                pct_end=94.0,
                on_progress=on_progress,
            )
        else:
            out_path = work_dir / "video_audio.mp3"
            cmd += [
                "-vn", "-c:a", "libmp3lame",
                "-b:a", settings.MP3_BITRATE,
                "-ar", str(settings.AUDIO_SAMPLE_RATE), "-ac", "2", str(out_path),
            ]
            await _run_ffmpeg_with_progress(
                cmd,
                "video->mp3",
                stage=f"🎵 Извлечение MP3 ({settings.MP3_BITRATE})",
                expected_duration=expected_aud_dur,
                pct_start=4.0,
                pct_end=94.0,
                on_progress=on_progress,
            )
        pr = await probe_media(out_path)
        return RenderResult(path=out_path, duration=max(1, int(round(pr.duration))))

    # ── Visual export (circle / video / gif) ──────────────────────────────────
    use_outro = (not preview_only) and bool(outro_slug and outro_slug != "none")
    outro_spec = outros.get(outro_slug) if use_outro else None
    outro_dur = outro_spec.duration if outro_spec else 0.0

    if preview_only:
        max_out = settings.VIDEO_PREVIEW_DURATION_SEC
    elif fmt == "gif":
        max_out = max(1.0, settings.GIF_MAX_DURATION_SEC - outro_dur)
    elif fmt == "circle":
        max_out = max(1.0, settings.CIRCLE_MAX_DURATION_SEC - outro_dur)
    else:
        max_out = None

    ss, raw_len = _compute_trim(duration, trim_start, trim_end, speed=speed, max_output_sec=max_out)
    want_audio = fmt != "gif" and sound_mode != "mute" and (
        (sound_mode == "replace" and replace_audio is not None) or has_audio
    )
    need_audio_track = fmt != "gif" and (want_audio or outro_spec is not None)

    # First pass: render main edited video segment
    main_out = work_dir / ("main_preview.mp4" if preview_only else "main_stage.mp4")
    inputs: list[str] = []
    if ss > 0:
        inputs += ["-ss", f"{ss:.2f}"]
    if raw_len is not None:
        inputs += ["-t", f"{raw_len:.2f}"]
    inputs += ["-i", str(source_path)]

    extra_audio_idx: int | None = None
    if fmt != "gif" and sound_mode == "replace" and replace_audio is not None:
        inputs += ["-stream_loop", "-1", "-i", str(replace_audio)]
        extra_audio_idx = 1

    raw_est = raw_len if raw_len is not None else max(0.5, duration - ss)
    expected_main_dur = max(0.5, raw_est / max(0.25, speed))
    if max_out is not None:
        expected_main_dur = min(expected_main_dur, max_out)

    fade_in, fade_out = (0.0, 0.0)
    if fmt in ("video", "gif"):
        fade_in, fade_out = clamp_fade_pair(fade_in_raw, fade_out_raw, expected_main_dur)
    has_fade = fade_in > 0.0 or fade_out > 0.0

    # Video filtergraph
    fc_parts: list[str] = []
    v_steps = build_video_transform_list(rotation, mirror, vfilter)
    if abs(speed - 1.0) > 1e-4:
        v_steps.append(f"setpts=(PTS-STARTPTS)/{speed:.4f}")
    elif has_fade:
        v_steps.append("setpts=PTS-STARTPTS")

    if fmt == "circle":
        if v_steps:
            fc_parts.append(f"[0:v]{','.join(v_steps)}[v_tr]")
            v_in = "v_tr"
        else:
            v_in = "0:v"
        fc_parts.append(
            build_circle_graph(
                v_in,
                "v_sq",
                size=settings.CIRCLE_SIZE,
                fit_mode=circle_fit,
                align=circle_align,
                bg_mode=circle_bg,
            )
        )
        fc_parts.append(f"[v_sq]fps={settings.CIRCLE_FPS},format=yuv420p[vout]")
    elif fmt == "gif":
        v_steps.extend(build_video_scale_filters(video_stretch, max_dim=settings.GIF_MAX_DIM, ensure_even=True))
        if fade_in > 0.0:
            v_steps.append(f"fade=t=in:st=0:d={fade_in:.3f}:color=black")
        if fade_out > 0.0:
            fo_st = max(0.0, expected_main_dur - fade_out)
            v_steps.append(f"fade=t=out:st={fo_st:.3f}:d={fade_out:.3f}:color=black")
        v_steps.append(f"fps={settings.GIF_FPS},format=yuv420p")
        fc_parts.append(f"[0:v]{','.join(v_steps)}[vout]")
    else:  # video
        v_steps.extend(build_video_scale_filters(video_stretch, max_dim=settings.VIDEO_MAX_DIM, ensure_even=True))
        if fade_in > 0.0:
            v_steps.append(f"fade=t=in:st=0:d={fade_in:.3f}:color=black")
        if fade_out > 0.0:
            fo_st = max(0.0, expected_main_dur - fade_out)
            v_steps.append(f"fade=t=out:st={fo_st:.3f}:d={fade_out:.3f}:color=black")
        if outro_spec is not None:
            v_steps.append(f"fps={settings.VIDEO_FPS}")
        v_steps.append("format=yuv420p")
        fc_parts.append(f"[0:v]{','.join(v_steps)}[vout]")

    # Audio filtergraph
    map_args = ["-map", "[vout]"]
    audio_codec_args: list[str] = []
    if fmt == "gif":
        audio_codec_args = ["-an"]
    elif want_audio:
        a_src = f"{extra_audio_idx}:a" if extra_audio_idx is not None else "0:a"
        vol = VIDEO_SOUND_VOLUME.get(sound_mode, 1.0)
        eff_speed = 1.0 if extra_audio_idx is not None else speed
        eff_pitch = False if extra_audio_idx is not None else speed_pitch
        post_af: list[str] = []
        if fmt == "video" and has_fade and fade_audio:
            post_af.append("asetpts=PTS-STARTPTS")
            if fade_in > 0.0:
                post_af.append(f"afade=t=in:st=0:d={fade_in:.3f}:curve=qsin")
            if fade_out > 0.0:
                fo_st = max(0.0, expected_main_dur - fade_out)
                post_af.append(f"afade=t=out:st={fo_st:.3f}:d={fade_out:.3f}:curve=qsin")
        post_af.append(f"aresample={settings.AUDIO_SAMPLE_RATE},aformat=channel_layouts=stereo")
        af_graph = build_audio_filtergraph(
            a_src,
            "aout",
            speed=eff_speed,
            speed_pitch=eff_pitch,
            bassboost_cfg=bassboost_cfg,
            underwater_cfg=underwater_cfg,
            expected_duration=expected_main_dur,
            volume=vol,
            post_filters=post_af,
        )
        assert af_graph is not None
        fc_parts.append(af_graph)
        map_args += ["-map", "[aout]"]
        audio_codec_args = [
            "-c:a", "aac", "-b:a", settings.AAC_BITRATE,
            "-ac", "2", "-ar", str(settings.AUDIO_SAMPLE_RATE), "-shortest",
        ]
    elif need_audio_track:
        # Outro has audio, main video is silent -> inject bounded silent audio stream
        expected_dur = max(0.5, (raw_len if raw_len is not None else max(0.5, duration - ss)) / max(0.25, speed))
        fc_parts.append(
            f"anullsrc=channel_layout=stereo:sample_rate={settings.AUDIO_SAMPLE_RATE},atrim=0:{expected_dur:.3f}[aout]"
        )
        map_args += ["-map", "[aout]"]
        audio_codec_args = [
            "-c:a", "aac", "-b:a", settings.AAC_BITRATE,
            "-ac", "2", "-ar", str(settings.AUDIO_SAMPLE_RATE), "-shortest",
        ]
    else:
        audio_codec_args = ["-an"]

    crf = str(
        settings.PREVIEW_CRF
        if preview_only
        else (settings.CIRCLE_CRF if fmt == "circle" else (settings.GIF_CRF if fmt == "gif" else settings.VIDEO_CRF))
    )
    cmd = [
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", ";".join(fc_parts),
        *map_args,
        "-c:v", "libx264",
        "-preset", settings.FFMPEG_PREVIEW_PRESET if preview_only else settings.FFMPEG_PRESET,
        "-crf", crf,
        *audio_codec_args,
        "-movflags", "+faststart",
        str(main_out),
    ]
    if preview_only:
        stage1_label = f"👁 Рендер превью ({int(settings.VIDEO_PREVIEW_DURATION_SEC)} сек)"
    elif outro_spec is not None:
        stage1_label = "🎞 Кодирование основы (1/2)"
    elif fmt == "circle":
        stage1_label = f"⭕ Кодирование кружка ({settings.CIRCLE_SIZE}×{settings.CIRCLE_SIZE})"
    elif fmt == "gif":
        stage1_label = "🎞 Кодирование GIF"
    else:
        stage1_label = "🎬 Кодирование видео"

    await _run_ffmpeg_with_progress(
        cmd,
        f"video->{fmt}",
        stage=stage1_label,
        expected_duration=expected_main_dur,
        pct_start=4.0,
        pct_end=64.0 if outro_spec is not None else 91.0,
        on_progress=on_progress,
    )

    final_path = main_out

    # Second pass (if outro effect is selected): seamlessly scale & concatenate outro
    if outro_spec is not None:
        if on_progress:
            await on_progress(
                RenderProgress(
                    stage=f"✨ Подготовка эффекта «{outro_spec.title}» (2/2)",
                    percent=66.0,
                    force=True,
                )
            )
        outro_path = await outros.resolve_path(outro_spec.slug)
        main_probe = await probe_media(main_out)
        outro_probe = await probe_media(outro_path)
        tw = main_probe.width or settings.CIRCLE_SIZE
        th = main_probe.height or settings.CIRCLE_SIZE
        fps_target = settings.GIF_FPS if fmt == "gif" else settings.VIDEO_FPS

        merged_out = work_dir / f"final_{fmt}.mp4"
        outro_v = (
            f"[1:v]scale={tw}:{th}:force_original_aspect_ratio=decrease:flags=lanczos,"
            f"pad={tw}:{th}:(ow-iw)/2:(oh-ih)/2:color=black,"
            f"setsar=1,fps={fps_target},format=yuv420p[ov]"
        )
        main_v = f"[0:v]setsar=1,fps={fps_target},format=yuv420p[mv]"

        if fmt == "gif":
            fc = f"{main_v};{outro_v};[mv][ov]concat=n=2:v=1:a=0[vcat]"
            cat_cmd = [
                "ffmpeg", "-y",
                "-i", str(main_out),
                "-i", str(outro_path),
                "-filter_complex", fc,
                "-map", "[vcat]",
                "-c:v", "libx264", "-preset", settings.FFMPEG_PRESET, "-crf", str(settings.GIF_CONCAT_CRF), "-pix_fmt", "yuv420p",
                "-an", "-movflags", "+faststart",
                str(merged_out),
            ]
        else:
            sr = settings.AUDIO_SAMPLE_RATE
            if outro_probe.has_audio:
                outro_a = f"[1:a]aresample={sr},aformat=channel_layouts=stereo[oa]"
            else:
                outro_a = f"anullsrc=channel_layout=stereo:sample_rate={sr},atrim=0:{max(0.5, outro_probe.duration):.2f}[oa]"
            main_a = f"[0:a]aresample={sr},aformat=channel_layouts=stereo[ma]"
            fc = f"{main_v};{outro_v};{main_a};{outro_a};[mv][ma][ov][oa]concat=n=2:v=1:a=1[vcat][acat]"
            cat_cmd = [
                "ffmpeg", "-y",
                "-i", str(main_out),
                "-i", str(outro_path),
                "-filter_complex", fc,
                "-map", "[vcat]", "-map", "[acat]",
                "-c:v", "libx264", "-preset", settings.FFMPEG_PRESET, "-crf", str(settings.VIDEO_CRF), "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", settings.AAC_BITRATE, "-ac", "2", "-ar", str(sr),
                "-movflags", "+faststart",
                str(merged_out),
            ]
        expected_cat_dur = (main_probe.duration or expected_main_dur) + (outro_probe.duration or outro_dur)
        await _run_ffmpeg_with_progress(
            cat_cmd,
            f"concat-outro->{fmt}",
            stage=f"✨ Склейка с «{outro_spec.title}» (2/2)",
            expected_duration=expected_cat_dur,
            pct_start=68.0,
            pct_end=92.0,
            on_progress=on_progress,
        )
        final_path = merged_out

    # Extract thumbnail for Telegram player
    if on_progress:
        await on_progress(
            RenderProgress(
                stage="🖼 Создание миниатюры",
                percent=94.0,
                size_bytes=final_path.stat().st_size if final_path.exists() else None,
                force=True,
            )
        )
    pr = await probe_media(final_path)
    thumb_raw = work_dir / "out_thumb_raw.jpg"
    thumb_path: Path | None = None
    thumb_seek = 0.1
    if fade_in > 0.0 and pr.duration > 0.3:
        if fade_out > 0.0:
            thumb_seek = max(0.1, min(pr.duration - 0.1, (fade_in + max(fade_in, pr.duration - fade_out)) / 2.0))
        else:
            thumb_seek = max(0.1, min(pr.duration * 0.8, fade_in + 0.3))
    try:
        await _run_ffmpeg(
            ["ffmpeg", "-y", "-ss", f"{thumb_seek:.2f}", "-i", str(final_path), "-frames:v", "1", "-q:v", "4", str(thumb_raw)],
            "thumb",
        )
        if thumb_raw.exists():
            thumb_path = make_telegram_thumbnail(thumb_raw, work_dir / "out_thumb.jpg")
    except Exception:
        thumb_path = None

    return RenderResult(
        path=final_path,
        duration=max(1, int(round(pr.duration))),
        width=pr.width,
        height=pr.height,
        thumbnail_path=thumb_path,
    )


def estimate_effective_duration(
    duration: float,
    state: dict[str, Any],
    *,
    is_audio: bool = False,
) -> float:
    ss = float(state.get("trim_start") or 0.0)
    te = state.get("trim_end")
    seg = (float(te) - ss) if (te is not None and float(te) > ss) else max(0.0, duration - ss)
    speed = float(state.get("speed", 1.0))
    if is_audio:
        slw = str(state.get("slowed", "none"))
        speed *= SLOWED_SPEED_MULT.get(slw, 1.0)
    return seg / max(0.25, speed)


def effective_visual_duration(
    duration: float,
    state: dict[str, Any],
    outros: OutroManager | None = None,
) -> float:
    """Exact duration (seconds) of the main visual segment that Fade In / Fade Out applies to."""
    eff = estimate_effective_duration(duration, state, is_audio=False)
    fmt = state.get("format", "circle")
    outro_dur = 0.0
    if outros is not None:
        outro_slug = state.get("outro")
        if outro_slug and outro_slug != "none":
            spec = outros.get(outro_slug)
            if spec:
                outro_dur = spec.duration
    if fmt == "gif":
        eff = min(eff, max(1.0, settings.GIF_MAX_DURATION_SEC - outro_dur))
    elif fmt == "circle":
        eff = min(eff, max(1.0, settings.CIRCLE_MAX_DURATION_SEC - outro_dur))
    return max(settings.MIN_TRIM_DURATION_SEC, round(eff, 2))
