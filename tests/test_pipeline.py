"""
End-to-end automated verification suite for Mp3ToolsBot:
  - Bot API 10.5 Rich Message schema validation across ALL views & submenus
  - Time interval parser & formatting helpers
  - SQLite persistence CRUD
  - Real FFmpeg + Pillow + Mutagen pipelines (all 5 video formats, both audio formats,
    all 10 video filters, all 10 built-in outros, silent video + outro, circle preview mask,
    ID3 tags + embedded cover round-trip)
  - Full router simulation with mocked BotAPI
"""
from __future__ import annotations

import asyncio
import shutil
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image

from src.config import Config
from src.db import Database, EditorSession, MediaRecord, UserSettings
from src.handlers.app import BotApp
from src.handlers.router import handle_update
from src.media.filters import (
    BASSBOOST_STYLES,
    UNDERWATER_OPTIONS,
    VIDEO_FILTERS,
    apply_bassboost_style,
    clamp_fade_pair,
    format_bassboost,
    format_video_stretch,
    parse_bassboost_freq,
    parse_bassboost_input,
    parse_combined_fade_input,
    parse_single_fade_input,
    parse_video_stretch,
)
from src.media.outros import BUILTIN_OUTROS, OutroManager
from src.media.preview import generate_video_preview_image
from src.media.probe import extract_audio_tags_and_cover, parse_time_interval, probe_media
from src.media.processor import RenderProgress, render_audio, render_video
from src.ui.audio_editor import default_audio_state, render_audio_editor_view
from src.ui.progress import ProgressSnapshot, build_progress_card, render_progress_bar
from src.ui.menus import (
    build_instruction_forward_without_bot,
    build_instruction_how_to_use,
    build_instructions_menu,
    build_my_files_menu,
    build_settings_menu,
    build_settings_prompt,
    build_start_menu,
)
from src.ui.video_editor import default_video_state, render_video_editor_view


def validate_rich_message(rm: dict[str, Any], label: str) -> None:
    assert isinstance(rm, dict), f"{label}: must be dict"
    blocks = rm.get("blocks")
    assert isinstance(blocks, list) and 1 <= len(blocks) <= 500, f"{label}: bad blocks"
    for idx, b in enumerate(blocks):
        btype = b.get("type")
        assert btype, f"{label}[{idx}]: missing block type"
        if btype == "buttons":
            btns = b.get("buttons")
            assert isinstance(btns, list) and 1 <= len(btns) <= 8, f"{label}[{idx}]: 1-8 buttons"
            if "align" in b:
                assert b["align"] in ("left", "center", "right"), f"{label}[{idx}]: bad align"
            for bi, button in enumerate(btns):
                assert button.get("text"), f"{label}[{idx}].btn[{bi}]: empty text"
                style = button.get("style")
                if style is not None:
                    assert style in ("primary", "success", "danger", "link"), f"{label}: bad style {style}"
                action_keys = [
                    k for k in (
                        "url", "callback_data", "web_app", "login_url",
                        "switch_inline_query", "switch_inline_query_current_chat",
                        "switch_inline_query_chosen_chat", "copy_text", "disabled",
                    )
                    if k in button
                ]
                assert len(action_keys) == 1, f"{label}[{idx}].btn[{bi}]: expected 1 action, got {action_keys}"
                if "callback_data" in button:
                    cb_bytes = button["callback_data"].encode("utf-8")
                    assert 1 <= len(cb_bytes) <= 64, (
                        f"{label}[{idx}].btn[{bi}]: callback_data {len(cb_bytes)}B > 64B: {button['callback_data']}"
                    )
        elif btype == "table":
            cells = b.get("cells")
            assert isinstance(cells, list) and len(cells) >= 1
            for row in cells:
                assert 1 <= len(row) <= 20
                for cell in row:
                    assert cell.get("align") in ("left", "center", "right"), f"{label}: missing/bad align"
                    assert cell.get("valign") in ("top", "middle", "bottom"), f"{label}: missing/bad valign"
        elif btype == "heading":
            assert 1 <= int(b.get("size", 0)) <= 6
        elif btype == "photo":
            ph = b.get("photo")
            assert isinstance(ph, dict) and ph.get("type") == "photo" and ph.get("media")
        elif btype == "blockquote":
            assert isinstance(b.get("blocks"), list) and len(b["blocks"]) >= 1


async def _run_cmd(*args: str) -> None:
    proc = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed: {' '.join(args)}\n{stderr.decode(errors='replace')[-500:]}")


async def test_ui_schemas(outros: OutroManager) -> None:
    print("[1/5] Validating ALL Bot API 10.5 Rich Message UI schemas...")
    validate_rich_message(build_start_menu(), "start")
    validate_rich_message(build_instructions_menu(), "help")
    validate_rich_message(build_instruction_how_to_use(), "help_use")
    validate_rich_message(build_instruction_forward_without_bot(), "help_fwd")

    us = UserSettings(user_id=1, default_artist="Artist", default_title="Title", default_cover_path="/tmp/x.jpg")
    validate_rich_message(build_settings_menu(us), "settings")
    for f in ("art", "tit", "cov"):
        validate_rich_message(build_settings_prompt(f, us, cover_media="attach://cover"), f"settings_{f}")

    dummy_rec = MediaRecord(
        id=1, user_id=1, kind="video", local_path="/tmp/a.mp4", original_name="sample_video.mp4",
        tg_file_id="f1", duration=59.0, size_bytes=14_700_000, width=1080, height=1920,
        fps=60.0, bitrate_kbps=192, codec="MP3", artist="RewiX_X • Suno", title="Track",
        cover_path=None, has_audio=True, created_at=0.0,
    )
    validate_rich_message(build_my_files_menu([dummy_rec] * 10, 10, 0), "my_files_p0")
    validate_rich_message(build_my_files_menu([dummy_rec] * 2, 10, 1), "my_files_p1")

    for fmt in ("circle", "video", "gif", "voice", "mp3"):
        st = default_video_state("video")
        st["format"] = fmt
        sess = EditorSession(
            sid="a1b2c3", user_id=1, chat_id=1, message_id=10, file_id=1,
            editor_type="video", state=st, view="main", pending_input=None,
            preview_file_id=None, preview_sig=None, updated_at=0.0,
        )
        validate_rich_message(
            render_video_editor_view(sess, dummy_rec, outros, photo_media="attach://preview"),
            f"video_main_{fmt}",
        )

    for view in (
        "trim", "speed", "filter", "outro:0", "outro:1", "sound", "sound_wait",
        "bassboost", "bb_freq", "underwater", "uw_range", "uw_fin", "uw_fout",
        "circle_align", "circle_bg", "stretch", "fade", "fade_in", "fade_out",
    ):
        sess.view = view
        validate_rich_message(render_video_editor_view(sess, dummy_rec, outros), f"video_{view}")
    apply_bassboost_style(sess.state, "phonk")
    sess.view = "bassboost"
    validate_rich_message(render_video_editor_view(sess, dummy_rec, outros), "video_bassboost_active")
    sess.state["video_stretch"] = "ar:2:1"
    sess.view = "stretch"
    validate_rich_message(render_video_editor_view(sess, dummy_rec, outros), "video_stretch_custom")

    for fmt in ("audio", "voice"):
        ast = default_audio_state(dummy_rec)
        ast["format"] = fmt
        asess = EditorSession(
            sid="d4e5f6", user_id=1, chat_id=1, message_id=11, file_id=1,
            editor_type="audio", state=ast, view="main", pending_input=None,
            preview_file_id=None, preview_sig=None, updated_at=0.0,
        )
        validate_rich_message(
            render_audio_editor_view(asess, dummy_rec, cover_media="attach://cover"),
            f"audio_main_{fmt}",
        )

    for view in (
        "bassboost", "bb_freq", "underwater", "uw_range", "uw_fin", "uw_fout",
        "mastering", "slowed", "8d", "speed", "trim", "inp_artist", "inp_title", "inp_cover",
    ):
        asess.view = view
        validate_rich_message(
            render_audio_editor_view(asess, dummy_rec, cover_media="attach://cover"),
            f"audio_{view}",
        )

    # Time interval parser checks
    assert parse_time_interval("0:05-0:20", 60.0) == (5.0, 20.0)
    assert parse_time_interval("5 – 30", 60.0) == (5.0, 30.0)
    assert parse_time_interval("10-", 45.0) == (10.0, 45.0)
    for bad in ("abc", "0:30-0:10", "5-5.1"):
        try:
            parse_time_interval(bad, 60.0)
            raise AssertionError(f"Should have failed: {bad}")
        except ValueError:
            pass
    # Video stretch parser checks
    assert parse_video_stretch("1:1") == "1_1"
    assert parse_video_stretch("16:9") == "16_9"
    assert parse_video_stretch("9/16") == "9_16"
    assert parse_video_stretch("2:1") == "ar:2:1"
    assert parse_video_stretch("x2") == "w20"
    assert parse_video_stretch("х1,5") == "w15"
    assert parse_video_stretch("x2.5") == "wx:2.5"
    assert parse_video_stretch("h2") == "h20"
    assert parse_video_stretch("выкл") == "none"
    assert format_video_stretch("ar:2:1") == "2:1"
    for bad in ("abc", "10:1", "x9", "0:1"):
        try:
            parse_video_stretch(bad)
            raise AssertionError(f"Should have failed: {bad}")
        except ValueError:
            pass
    # Bassboost parser checks
    assert parse_bassboost_input("450") == (450, None)
    assert parse_bassboost_input("60hz") == (None, 60)
    assert parse_bassboost_input("450 60гц") == (450, 60)
    assert parse_bassboost_input("выкл") == (0, None)
    assert parse_bassboost_freq("72 Гц") == 72
    assert format_bassboost({"bassboost": 500, "bb_style": "phonk"}) == "500% Фонк"
    for bad in ("abc", "50%", "2000", "10hz", "999hz"):
        try:
            parse_bassboost_input(bad)
            raise AssertionError(f"Should have failed: {bad}")
        except ValueError:
            pass
    # Fade duration validation (10s video rules)
    assert parse_single_fade_input("10", "in", 0.0, 10.0) == 10.0
    assert parse_single_fade_input("10", "out", 0.0, 10.0) == 10.0
    assert parse_combined_fade_input("5 5", 0.0, 0.0, 10.0) == (5.0, 5.0)
    assert parse_combined_fade_input("2 3", 0.0, 0.0, 10.0) == (2.0, 3.0)
    assert parse_combined_fade_input("вход 10", 0.0, 0.0, 10.0) == (10.0, 0.0)
    assert parse_combined_fade_input("выход 10", 0.0, 0.0, 10.0) == (0.0, 10.0)
    assert clamp_fade_pair(8.0, 8.0, 10.0) == (5.0, 5.0)
    for bad_fn in (
        lambda: parse_combined_fade_input("10 10", 0.0, 0.0, 10.0),
        lambda: parse_single_fade_input("10", "out", 10.0, 10.0),
        lambda: parse_single_fade_input("2", "out", 10.0, 10.0),
        lambda: parse_single_fade_input("11", "in", 0.0, 10.0),
        lambda: parse_combined_fade_input("6", 0.0, 0.0, 10.0),
    ):
        try:
            bad_fn()
            raise AssertionError("Fade validation should have rejected invalid sum")
        except ValueError:
            pass

    # Progress card UI schema validation
    assert "50%" in render_progress_bar(50.0)
    validate_rich_message(
        build_progress_card(
            ProgressSnapshot(
                title="Создание: 🎬 Видео",
                stage="🎞 Кодирование основы (1/2)",
                percent=52.0,
                current_sec=15.0,
                total_sec=30.0,
                speed_x=3.4,
                fps=64.0,
                size_bytes=4_200_000,
                eta_sec=4.4,
                elapsed_sec=5.0,
                effects_summary=["Растяжение: 16:9", "Bassboost 500% Фонк (80 Гц)"],
            )
        ),
        "progress_card",
    )
    print("  ✓ All Rich Message views & time parser passed!")


async def test_all_outros(outros: OutroManager) -> None:
    print(f"[2/5] Generating & probing all {len(BUILTIN_OUTROS)} built-in outro effects...")
    for spec in BUILTIN_OUTROS:
        p = await outros.resolve_path(spec.slug)
        assert p.exists() and p.stat().st_size > 2000, f"Outro {spec.slug} missing/tiny"
        pr = await probe_media(p)
        assert pr.has_video and pr.has_audio and pr.duration > 0.5, f"Outro {spec.slug} invalid probe: {pr}"
    print(f"  ✓ All {len(BUILTIN_OUTROS)} built-in outros generated cleanly!")


async def test_media_pipelines(tmp: Path, outros: OutroManager) -> None:
    print("[3/5] Testing FFmpeg + Pillow + Mutagen media pipelines...")
    # Create synthetic vertical test video (360x640, 3s, stereo tone) + silent video + test audio + cover
    vid_path = tmp / "sample.mp4"
    silent_vid_path = tmp / "silent.mp4"
    aud_path = tmp / "sample.mp3"
    cover_path = tmp / "cover.jpg"

    await _run_cmd(
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=30:duration=3",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=3",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-shortest",
        str(vid_path),
    )
    await _run_cmd(
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=30:duration=2",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-an",
        str(silent_vid_path),
    )
    await _run_cmd(
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=44100:duration=4",
        "-c:a", "libmp3lame", "-b:a", "192k",
        str(aud_path),
    )
    Image.new("RGB", (600, 600), (40, 120, 220)).save(cover_path, format="JPEG", quality=90)

    vpr = await probe_media(vid_path)
    assert vpr.width == 360 and vpr.height == 640 and vpr.has_video and vpr.has_audio

    # Preview images: circle (crop/fit/stretch) + all video filters + rotated rect
    for fit_mode, bg in (("crop", "original"), ("fit", "original"), ("fit", "black"), ("stretch", "white")):
        out_jpg = tmp / f"prev_circle_{fit_mode}_{bg}.jpg"
        await generate_video_preview_image(
            vid_path, out_jpg, duration=vpr.duration, fmt="circle",
            rotation=90, mirror=True, vfilter="vhs",
            circle_fit=fit_mode, circle_align="top", circle_bg=bg,
        )
        im = Image.open(out_jpg)
        assert im.size == (512, 512), f"Circle preview size mismatch: {im.size}"
        # Corner pixel should be white (circle mask)
        r, g, b = im.getpixel((2, 2))
        assert r > 240 and g > 240 and b > 240, f"Expected white mask corner, got {(r, g, b)}"

    # Test every single color filter works on FFmpeg 4.4.2
    for preset in VIDEO_FILTERS:
        out_jpg = tmp / f"prev_flt_{preset.key}.jpg"
        await generate_video_preview_image(
            vid_path, out_jpg, duration=vpr.duration, fmt="video",
            rotation=90, vfilter=preset.key,
        )
        im = Image.open(out_jpg)
        assert im.width > im.height, f"Rotated 90deg vertical video should be landscape, got {im.size}"

    # Render video -> circle (with filter, rotation, mirror, fit+original bg, bassboost, outro!)
    st_circle = default_video_state("video")
    st_circle.update({
        "format": "circle", "rotation": 90, "mirror": True, "vfilter": "vintage",
        "circle_fit": "fit", "circle_bg": "original", "bassboost": 300,
        "speed": 1.25, "outro": "explosion",
    })
    res_circle = await render_video(
        vid_path, tmp / "out_circle", duration=vpr.duration, has_audio=True, state=st_circle, outros=outros
    )
    cpr = await probe_media(res_circle.path)
    assert cpr.width == 512 and cpr.height == 512 and cpr.has_audio and cpr.duration > 3.0
    assert res_circle.thumbnail_path and res_circle.thumbnail_path.exists()

    # Test video stretch previews & renders on 360x640 vertical sample
    for stretch_val, exp_w, exp_h in (
        ("1_1", 640, 640),
        ("16_9", 900, 506),
        ("w20", 720, 640),
        ("h20", 252, 900),
        ("ar:2:1", 900, 450),
    ):
        out_jpg = tmp / f"prev_stretch_{stretch_val.replace(':', '_')}.jpg"
        await generate_video_preview_image(
            vid_path, out_jpg, duration=vpr.duration, fmt="video",
            video_stretch=stretch_val,
        )
        im = Image.open(out_jpg)
        assert abs(im.width - exp_w) <= 2 and abs(im.height - exp_h) <= 2, (
            f"Stretch preview {stretch_val}: expected ~{exp_w}x{exp_h}, got {im.size}"
        )

    # Render stretched video (1:1 square, 16:9 widescreen + outro, w20 wide, h20 tall) & stretched GIF
    st_v_sq = default_video_state("video")
    st_v_sq.update({"format": "video", "video_stretch": "1_1"})
    res_v_sq = await render_video(
        vid_path, tmp / "out_video_sq", duration=vpr.duration, has_audio=True, state=st_v_sq, outros=outros
    )
    sq_pr = await probe_media(res_v_sq.path)
    assert sq_pr.width == 640 and sq_pr.height == 640, f"Expected 640x640, got {sq_pr.width}x{sq_pr.height}"

    st_v_wide = default_video_state("video")
    st_v_wide.update({"format": "video", "video_stretch": "16_9", "outro": "okak"})
    prog_events: list[RenderProgress] = []

    async def _collect_prog(ev: RenderProgress) -> None:
        prog_events.append(ev)

    res_v_wide = await render_video(
        vid_path, tmp / "out_video_wide", duration=vpr.duration, has_audio=True,
        state=st_v_wide, outros=outros, on_progress=_collect_prog,
    )
    wide_pr = await probe_media(res_v_wide.path)
    assert abs(wide_pr.width - 1138) <= 2 and wide_pr.height == 640, f"Expected ~1138x640, got {wide_pr.width}x{wide_pr.height}"
    assert len(prog_events) >= 4, f"Expected live FFmpeg progress events, got {len(prog_events)}"
    assert any(ev.percent is not None and ev.percent >= 90.0 for ev in prog_events)

    st_v_w2 = default_video_state("video")
    st_v_w2.update({"format": "video", "video_stretch": "w20"})
    res_v_w2 = await render_video(
        vid_path, tmp / "out_video_w2", duration=vpr.duration, has_audio=True, state=st_v_w2, outros=outros
    )
    w2_pr = await probe_media(res_v_w2.path)
    assert w2_pr.width == 720 and w2_pr.height == 640, f"Expected 720x640, got {w2_pr.width}x{w2_pr.height}"

    st_v_h2 = default_video_state("video")
    st_v_h2.update({"format": "video", "video_stretch": "h20"})
    res_v_h2 = await render_video(
        vid_path, tmp / "out_video_h2", duration=vpr.duration, has_audio=True, state=st_v_h2, outros=outros
    )
    h2_pr = await probe_media(res_v_h2.path)
    assert h2_pr.width == 360 and h2_pr.height == 1280, f"Expected 360x1280, got {h2_pr.width}x{h2_pr.height}"

    st_gif_st = default_video_state("video")
    st_gif_st.update({"format": "gif", "video_stretch": "1_1"})
    res_gif_st = await render_video(
        vid_path, tmp / "out_gif_sq", duration=vpr.duration, has_audio=True, state=st_gif_st, outros=outros
    )
    gsq_pr = await probe_media(res_gif_st.path)
    assert gsq_pr.width == 640 and gsq_pr.height == 640 and not gsq_pr.has_audio

    # Render video -> video with outro + noir filter
    st_vid = default_video_state("video")
    st_vid.update({"format": "video", "vfilter": "noir", "speed": 1.5, "outro": "okak"})
    res_vid = await render_video(
        vid_path, tmp / "out_video", duration=vpr.duration, has_audio=True, state=st_vid, outros=outros
    )
    assert (await probe_media(res_vid.path)).has_audio

    # Render silent video -> video + outro (must synthesize matching silent audio track)
    st_silent = default_video_state("video")
    st_silent.update({"format": "video", "outro": "plot_twist"})
    res_silent = await render_video(
        silent_vid_path, tmp / "out_silent", duration=2.0, has_audio=False, state=st_silent, outros=outros
    )
    assert (await probe_media(res_silent.path)).has_video

    # Render video -> GIF (muted H.264 MP4)
    st_gif = default_video_state("video")
    st_gif.update({"format": "gif", "vfilter": "vivid"})
    res_gif = await render_video(
        vid_path, tmp / "out_gif", duration=vpr.duration, has_audio=True, state=st_gif, outros=outros
    )
    gpr = await probe_media(res_gif.path)
    assert gpr.has_video and not gpr.has_audio

    # Render video -> voice & mp3 + preview clip
    st_v_voice = default_video_state("video")
    st_v_voice.update({"format": "voice", "bassboost": 200})
    res_vv = await render_video(
        vid_path, tmp / "out_vvoice", duration=vpr.duration, has_audio=True, state=st_v_voice, outros=outros
    )
    assert (await probe_media(res_vv.path)).codec == "OPUS"

    st_v_mp3 = default_video_state("video")
    st_v_mp3.update({"format": "mp3", "speed": 1.25})
    res_vm = await render_video(
        vid_path, tmp / "out_vmp3", duration=vpr.duration, has_audio=True, state=st_v_mp3, outros=outros
    )
    assert (await probe_media(res_vm.path)).codec == "MP3"

    res_prev = await render_video(
        vid_path, tmp / "out_prev", duration=vpr.duration, has_audio=True,
        state=st_circle, outros=outros, preview_only=True,
    )
    assert (await probe_media(res_prev.path)).width == 512

    # Render audio -> MP3 with ALL audio effects + ID3 tags + cover art round-trip
    st_aud = {
        "format": "audio", "artist": "RewiX_X", "title": "Test Track",
        "cover_path": str(cover_path), "bassboost": 666, "mastering": "club",
        "slowed": "classic", "audio_8d": "medium", "speed": 1.0,
        "trim_start": 0.2, "trim_end": 3.5,
    }
    res_aud = await render_audio(aud_path, tmp / "out_aud_mp3", duration=4.0, state=st_aud)
    assert res_aud.path.exists() and res_aud.thumbnail_path and res_aud.thumbnail_path.stat().st_size < 200_000
    rt_art, rt_tit, rt_cov = extract_audio_tags_and_cover(res_aud.path, tmp / "roundtrip_cover.jpg")
    assert rt_art == "RewiX_X" and rt_tit == "Test Track" and rt_cov and rt_cov.exists()

    # Test all 6 Bassboost styles (including extreme drive/acrusher, lowpass muffled, punch, phonk, sub, clean)
    for style_spec in BASSBOOST_STYLES:
        st_bb: dict[str, Any] = {"format": "audio", "bassboost": 800}
        apply_bassboost_style(st_bb, style_spec.key)
        st_bb["bassboost"] = 800
        res_bb = await render_audio(aud_path, tmp / f"out_bb_{style_spec.key}", duration=4.0, state=st_bb)
        assert res_bb.path.exists() and res_bb.path.stat().st_size > 1000, f"Bassboost {style_spec.key} failed"

    # Test all 3 Underwater presets (audio MP3, stereo voice, video + fade in/out, GIF + fade in/out, circle)
    for uw in UNDERWATER_OPTIONS:
        if uw.key == "none":
            continue
        res_uw = await render_audio(
            aud_path, tmp / f"out_uw_{uw.key}", duration=4.0,
            state={"format": "audio", "underwater": uw.key},
        )
        assert res_uw.path.exists() and res_uw.path.stat().st_size > 1000, f"Underwater {uw.key} failed"

    res_uw_dyn = await render_audio(
        aud_path, tmp / "out_uw_dynamic", duration=4.0,
        state={
            "format": "audio", "underwater": "deep",
            "uw_start": 0.5, "uw_end": 3.5, "uw_fade_in": 1.0, "uw_fade_out": 1.0,
        },
    )
    assert res_uw_dyn.path.exists() and res_uw_dyn.path.stat().st_size > 1000

    res_uw_v = await render_audio(
        aud_path, tmp / "out_uw_voice", duration=4.0,
        state={
            "format": "voice", "underwater": "classic",
            "uw_start": 0.5, "uw_end": 3.5, "uw_fade_in": 0.8, "uw_fade_out": 0.8,
        },
    )
    assert (await probe_media(res_uw_v.path)).codec == "OPUS"

    st_v_fade = default_video_state("video")
    st_v_fade.update({
        "format": "video", "underwater": "deep",
        "uw_start": 0.4, "uw_end": 2.6, "uw_fade_in": 0.7, "uw_fade_out": 0.7,
        "fade_in": 1.0, "fade_out": 1.0, "fade_audio": True,
    })
    res_v_fade = await render_video(
        vid_path, tmp / "out_video_fade_uw", duration=vpr.duration, has_audio=True, state=st_v_fade, outros=outros
    )
    vf_pr = await probe_media(res_v_fade.path)
    assert vf_pr.has_video and vf_pr.has_audio and res_v_fade.thumbnail_path and res_v_fade.thumbnail_path.exists()
    # Verify thumbnail wasn't taken from the pitch-black frame at t=0
    th_im = Image.open(res_v_fade.thumbnail_path).convert("RGB")
    th_bright = sum(th_im.getpixel((th_im.width // 2, th_im.height // 2)))
    assert th_bright > 30, f"Expected non-black thumbnail for faded video, got brightness {th_bright}"

    st_gif_fade = default_video_state("video")
    st_gif_fade.update({"format": "gif", "fade_in": 1.0, "fade_out": 1.0})
    res_gif_fade = await render_video(
        vid_path, tmp / "out_gif_fade", duration=vpr.duration, has_audio=True, state=st_gif_fade, outros=outros
    )
    assert (await probe_media(res_gif_fade.path)).has_video

    # Render audio -> Voice (OGG Opus with 8D + mastering + speed_pitch)
    st_aud_v = {
        "format": "voice", "bassboost": 200, "mastering": "vocal",
        "slowed": "none", "audio_8d": "fast", "speed": 1.5, "speed_pitch": True,
        "trim_start": None, "trim_end": None,
    }
    res_aud_v = await render_audio(aud_path, tmp / "out_aud_voice", duration=4.0, state=st_aud_v)
    assert (await probe_media(res_aud_v.path)).codec == "OPUS"

    # Also test slow speed_pitch (0.75) on video
    st_vid_pitch = default_video_state("video")
    st_vid_pitch.update({"format": "video", "speed": 0.75, "speed_pitch": True})
    res_vp = await render_video(
        vid_path, tmp / "out_vid_pitch", duration=vpr.duration, has_audio=True, state=st_vid_pitch, outros=outros
    )
    assert (await probe_media(res_vp.path)).duration >= 3.5
    print("  ✓ All FFmpeg, Pillow & Mutagen pipelines passed!")


async def test_db_and_router(tmp: Path, outros: OutroManager) -> None:
    print("[4/5] Testing SQLite DB + full mocked router interaction flow...")
    db = Database(tmp / "test.db")
    await db.start()

    class MockAPI:
        def __init__(self) -> None:
            self.calls: list[tuple[str, Any]] = []
            self._msg_id = 100

        async def send_rich_message(self, chat_id, rm, files=None, **_):
            validate_rich_message(rm, "mock_send_rich")
            self._msg_id += 1
            self.calls.append(("sendRichMessage", rm))
            # Simulate Telegram returning a cached photo file_id if a photo block exists
            out_blocks = []
            for b in rm["blocks"]:
                if b["type"] == "photo":
                    out_blocks.append({"type": "photo", "photo": [{"file_id": f"cached_photo_{self._msg_id}"}]})
            return {"message_id": self._msg_id, "rich_message": {"blocks": out_blocks}}

        async def edit_rich_message(self, chat_id, msg_id, rm, files=None):
            validate_rich_message(rm, "mock_edit_rich")
            self.calls.append(("editRichMessage", rm))
            out_blocks = []
            for b in rm["blocks"]:
                if b["type"] == "photo":
                    out_blocks.append({"type": "photo", "photo": [{"file_id": f"cached_photo_{msg_id}"}]})
            return {"message_id": msg_id, "rich_message": {"blocks": out_blocks}}

        async def send_message(self, chat_id, text, **_):
            self._msg_id += 1
            self.calls.append(("sendMessage", text))
            return {"message_id": self._msg_id}

        async def delete_message(self, chat_id, msg_id):
            self.calls.append(("deleteMessage", msg_id))
            return True

        async def answer_callback_query(self, cb_id, text=None, show_alert=False):
            self.calls.append(("answerCallbackQuery", text))
            return True

        async def send_chat_action(self, chat_id, action):
            return True

        async def download_file(self, file_id, dest_path: Path, on_progress=None):
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(tmp / "sample.mp4", dest_path)
            if on_progress:
                sz = dest_path.stat().st_size
                await on_progress(sz, sz)
            return dest_path

        async def send_video(self, chat_id, video_path, **_):
            self._msg_id += 1
            self.calls.append(("sendVideo", str(video_path)))
            return {"message_id": self._msg_id}

    cfg = Config(
        bot_token="test",
        bot_api_url="https://api.telegram.org",
        storage_dir=tmp,
        db_path=tmp / "test.db",
        files_dir=tmp / "files",
        tmp_dir=tmp / "tmp",
        outros_dir=tmp / "custom_outros",
        builtin_outros_dir=tmp / "outros_builtin",
        max_files_per_user=10,
        max_download_mb=20,
        log_level="INFO",
    )
    for d in (cfg.files_dir, cfg.tmp_dir, cfg.outros_dir, cfg.builtin_outros_dir):
        d.mkdir(parents=True, exist_ok=True)

    mock_api = MockAPI()
    app = BotApp(cfg, mock_api, db, outros)  # type: ignore[arg-type]

    try:
        # 1. /start -> help -> settings -> set artist text
        await handle_update(app, {"update_id": 1, "message": {"message_id": 1, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": "/start"}})
        await handle_update(app, {"update_id": 2, "callback_query": {"id": "c1", "from": {"id": 42}, "data": "m:set", "message": {"message_id": 101, "chat": {"id": 42}}}})
        await handle_update(app, {"update_id": 3, "callback_query": {"id": "c2", "from": {"id": 42}, "data": "m:set:art", "message": {"message_id": 101, "chat": {"id": 42}}}})
        await handle_update(app, {"update_id": 4, "message": {"message_id": 2, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": "DJ Test"}})
        assert (await db.get_user_settings(42)).default_artist == "DJ Test"

        # 2. Upload video -> switch format -> rotate -> open trim -> enter "0:01-0:02" -> open bassboost -> enter "450" -> close
        await handle_update(app, {
            "update_id": 5,
            "message": {
                "message_id": 3, "chat": {"id": 42, "type": "private"}, "from": {"id": 42},
                "video": {"file_id": "tg_v1", "file_size": 100_000, "width": 360, "height": 640, "duration": 3, "file_name": "clip.mp4"},
            },
        })
        recs, total = await db.list_user_files(42)
        assert total == 1 and recs[0].kind == "video"

        # Find created session ID
        async with db.conn.execute("SELECT sid, message_id FROM editor_sessions WHERE user_id = 42") as cur:
            row = await cur.fetchone()
        sid, ed_mid = row["sid"], row["message_id"]

        for cb_data in (f"v:{sid}:fmt:video", f"v:{sid}:rot", f"v:{sid}:mir", f"v:{sid}:view:trim"):
            await handle_update(app, {"update_id": 6, "callback_query": {"id": "c", "from": {"id": 42}, "data": cb_data, "message": {"message_id": ed_mid, "chat": {"id": 42}}}})

        # Send manual trim text
        await handle_update(app, {"update_id": 7, "message": {"message_id": 4, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": "0:01-0:02"}})
        sess = await db.get_session(sid)
        assert sess and sess.state["trim_start"] == 1.0 and sess.state["trim_end"] == 2.0 and sess.view == "main"

        # Open bassboost, send custom number 450, pick phonk style, tweak knobs & custom freq, return to main
        await handle_update(app, {"update_id": 8, "callback_query": {"id": "c", "from": {"id": 42}, "data": f"v:{sid}:view:bassboost", "message": {"message_id": ed_mid, "chat": {"id": 42}}}})
        await handle_update(app, {"update_id": 9, "message": {"message_id": 5, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": "450"}})
        sess = await db.get_session(sid)
        assert sess and sess.state["bassboost"] == 450 and sess.view == "bassboost"
        await handle_update(app, {"update_id": 91, "callback_query": {"id": "c", "from": {"id": 42}, "data": f"v:{sid}:bb:st:phonk", "message": {"message_id": ed_mid, "chat": {"id": 42}}}})
        await handle_update(app, {"update_id": 92, "callback_query": {"id": "c", "from": {"id": 42}, "data": f"v:{sid}:bb:drv", "message": {"message_id": ed_mid, "chat": {"id": 42}}}})
        await handle_update(app, {"update_id": 93, "callback_query": {"id": "c", "from": {"id": 42}, "data": f"v:{sid}:bb:wid", "message": {"message_id": ed_mid, "chat": {"id": 42}}}})
        await handle_update(app, {"update_id": 94, "callback_query": {"id": "c", "from": {"id": 42}, "data": f"v:{sid}:bb:cut", "message": {"message_id": ed_mid, "chat": {"id": 42}}}})
        await handle_update(app, {"update_id": 95, "callback_query": {"id": "c", "from": {"id": 42}, "data": f"v:{sid}:view:bb_freq", "message": {"message_id": ed_mid, "chat": {"id": 42}}}})
        await handle_update(app, {"update_id": 96, "message": {"message_id": 55, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": "55"}})
        sess = await db.get_session(sid)
        assert sess and sess.state["bb_style"] == "phonk" and sess.state["bb_freq"] == 55 and sess.state["bb_drive"] == "extreme" and sess.state["bb_cut_highs"] is True and sess.view == "bassboost"
        await handle_update(app, {"update_id": 97, "callback_query": {"id": "c", "from": {"id": 42}, "data": f"v:{sid}:back", "message": {"message_id": ed_mid, "chat": {"id": 42}}}})
        sess = await db.get_session(sid)
        assert sess and sess.view == "main"

        # Open stretch, pick preset 16_9, then enter custom ratio 2:1
        await handle_update(app, {"update_id": 10, "callback_query": {"id": "c", "from": {"id": 42}, "data": f"v:{sid}:view:stretch", "message": {"message_id": ed_mid, "chat": {"id": 42}}}})
        await handle_update(app, {"update_id": 11, "callback_query": {"id": "c", "from": {"id": 42}, "data": f"v:{sid}:vstr:16_9", "message": {"message_id": ed_mid, "chat": {"id": 42}}}})
        sess = await db.get_session(sid)
        assert sess and sess.state["video_stretch"] == "16_9" and sess.view == "main"
        sig_16_9 = sess.preview_sig
        await handle_update(app, {"update_id": 12, "callback_query": {"id": "c", "from": {"id": 42}, "data": f"v:{sid}:view:stretch", "message": {"message_id": ed_mid, "chat": {"id": 42}}}})
        await handle_update(app, {"update_id": 13, "message": {"message_id": 6, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": "2:1"}})
        sess = await db.get_session(sid)
        assert sess and sess.state["video_stretch"] == "ar:2:1" and sess.view == "main" and sess.preview_sig != sig_16_9

        # Test underwater (mode + range + smooth dive/surface) + fade callbacks
        await handle_update(app, {"update_id": 131, "callback_query": {"id": "c", "from": {"id": 42}, "data": f"v:{sid}:uw:m:deep", "message": {"message_id": ed_mid, "chat": {"id": 42}}}})
        await handle_update(app, {"update_id": 1311, "callback_query": {"id": "c", "from": {"id": 42}, "data": f"v:{sid}:view:uw_range", "message": {"message_id": ed_mid, "chat": {"id": 42}}}})
        await handle_update(app, {"update_id": 1312, "message": {"message_id": 56, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": "0:00-0:01"}})
        await handle_update(app, {"update_id": 1313, "callback_query": {"id": "c", "from": {"id": 42}, "data": f"v:{sid}:uw:both", "message": {"message_id": ed_mid, "chat": {"id": 42}}}})
        await handle_update(app, {"update_id": 132, "callback_query": {"id": "c", "from": {"id": 42}, "data": f"v:{sid}:fade:both", "message": {"message_id": ed_mid, "chat": {"id": 42}}}})
        sess = await db.get_session(sid)
        assert sess and sess.state["underwater"] == "deep" and sess.state["uw_start"] == 0.0 and sess.state["uw_end"] == 1.0
        assert sess.state["uw_fade_in"] > 0 and sess.state["uw_fade_out"] > 0
        assert sess.state["fade_in"] > 0 and sess.state["fade_out"] > 0
        await handle_update(app, {"update_id": 133, "callback_query": {"id": "c", "from": {"id": 42}, "data": f"v:{sid}:back", "message": {"message_id": ed_mid, "chat": {"id": 42}}}})

        # Export video via router (`go`) and confirm live progress card + sendVideo executed cleanly
        await handle_update(app, {"update_id": 135, "callback_query": {"id": "c", "from": {"id": 42}, "data": f"v:{sid}:go", "message": {"message_id": ed_mid, "chat": {"id": 42}}}})
        assert any(name == "sendVideo" for name, _ in mock_api.calls), "Expected sendVideo call on export"

        # Close editor and verify lock + session temp file cleanup
        fake_repaud = cfg.files_dir / "42" / f"repaud_{sid}_abc123.mp3"
        fake_repaud.parent.mkdir(parents=True, exist_ok=True)
        fake_repaud.write_bytes(b"temp")
        fake_default_cov = cfg.files_dir / "42" / "default_cover.jpg"
        fake_default_cov.write_bytes(b"keep")
        sess_before_close = await db.get_session(sid)
        assert sess_before_close is not None
        sess_before_close.state["replace_audio_path"] = str(fake_repaud)
        sess_before_close.state["cover_path"] = str(fake_default_cov)
        await db.save_session(sess_before_close)

        await handle_update(app, {"update_id": 14, "callback_query": {"id": "c", "from": {"id": 42}, "data": f"v:{sid}:close", "message": {"message_id": ed_mid, "chat": {"id": 42}}}})
        assert await db.get_session(sid) is None
        assert not fake_repaud.exists(), "Session-owned repaud file should be deleted on close"
        assert fake_default_cov.exists(), "Shared default_cover.jpg must NOT be deleted on session close"
        assert f"s:{sid}" not in app._session_locks, "Session lock should be released on close"

        # Verify stale session TTL cleanup
        stale_sess = await db.create_session(
            user_id=42, chat_id=42, message_id=999, file_id=recs[0].id, editor_type="video", state={}
        )
        await db.conn.execute("UPDATE editor_sessions SET updated_at = 1.0 WHERE sid = ?", (stale_sess.sid,))
        await db.conn.commit()
        removed_cnt = await db.cleanup_stale_sessions(ttl_hours=1)
        assert removed_cnt == 1 and await db.get_session(stale_sess.sid) is None

        # Verify deterministic md5 slug for custom outros
        custom_outro = tmp / "custom_outros" / "Custom_Clip.mp4"
        shutil.copy(tmp / "sample.mp4", custom_outro)
        await outros.refresh()
        import hashlib
        expected_slug = f"c_{hashlib.md5(b'Custom_Clip.mp4').hexdigest()[:8]}"
        assert outros.get(expected_slug) is not None, f"Expected deterministic md5 slug {expected_slug}"

        # 3. Forwarded Bot API 10.5 Rich Message containing an embedded video block (e.g. forwarded from TikTokHataniBot)
        await handle_update(app, {
            "update_id": 15,
            "message": {
                "message_id": 7,
                "chat": {"id": 42, "type": "private"},
                "from": {"id": 42},
                "forward_origin": {"type": "user", "date": 1700000000},
                "rich_message": {
                    "blocks": [
                        {
                            "type": "video",
                            "video": {
                                "file_id": "tg_rich_v1",
                                "file_size": 120_000,
                                "width": 360,
                                "height": 640,
                                "duration": 3,
                                "file_name": "tiktok_rich.mp4",
                            },
                        },
                        {"type": "paragraph", "text": "Forwarded rich video"},
                    ]
                },
            },
        })
        recs, total = await db.list_user_files(42)
        assert total == 2 and recs[0].original_name == "tiktok_rich.mp4" and recs[0].kind == "video"
        async with db.conn.execute("SELECT sid FROM editor_sessions WHERE user_id = 42") as cur:
            row2 = await cur.fetchone()
        assert row2 is not None, "Expected editor session created for forwarded Rich Message video"
    finally:
        await db.close()
    print("  ✓ SQLite DB & full router interaction flow passed!")


async def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="mp3tools_test_"))
    try:
        outros = OutroManager(tmp / "custom_outros", tmp / "outros_builtin")
        await outros.refresh()
        await test_ui_schemas(outros)
        await test_all_outros(outros)
        await test_media_pipelines(tmp, outros)
        await test_db_and_router(tmp, outros)
        print("[5/5] ALL TESTS PASSED!")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
