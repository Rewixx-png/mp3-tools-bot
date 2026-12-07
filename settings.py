"""
Central project settings for mp3-tools-bot.

All tunable limits, FFmpeg quality/codec presets, effect ranges, timeouts,
pagination sizes, and supported extensions live here.
Environment variables from `.env` (secrets & deployment paths) are loaded in `src/config.py`
and override the defaults defined below where applicable.
"""
from __future__ import annotations

# ── Environment / Deployment Defaults (overridable via .env) ──────────────────
DEFAULT_BOT_API_URL: str = "https://api.telegram.org"
DEFAULT_STORAGE_DIR: str = "./data"
DEFAULT_MAX_FILES_PER_USER: int = 30
DEFAULT_MAX_DOWNLOAD_MB: int = 20
DEFAULT_LOG_LEVEL: str = "INFO"
DEFAULT_MAX_CONCURRENT_RENDERS: int = 3
DEFAULT_SESSION_TTL_HOURS: int = 72
CLEANUP_TMP_ON_STARTUP: bool = True

OUTROS_DIR_REL: tuple[str, ...] = ("assets", "outros")
BUILTIN_OUTROS_SUBDIR: str = "outros_builtin"
DB_FILENAME: str = "bot.db"

# ── Supported Media Formats & System Fonts ────────────────────────────────────
AUDIO_MIME_PREFIXES: tuple[str, ...] = ("audio/",)
VIDEO_MIME_PREFIXES: tuple[str, ...] = ("video/",)
AUDIO_EXTS: frozenset[str] = frozenset({".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".wma"})
VIDEO_EXTS: frozenset[str] = frozenset({".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".3gp"})
OUTRO_VIDEO_EXTS: frozenset[str] = frozenset({".mp4", ".mov", ".mkv", ".webm"})

FONT_CANDIDATES: tuple[str, ...] = (
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
)

# ── Video / Circle / GIF Render Limits & Quality ──────────────────────────────
VIDEO_MAX_DIM: int = 1280
GIF_MAX_DIM: int = 720
CIRCLE_SIZE: int = 512
PREVIEW_IMAGE_MAX_DIM: int = 900
COVER_MAX_DIM: int = 1000
THUMBNAIL_MAX_DIM: int = 320
THUMBNAIL_MAX_BYTES: int = 195_000
THUMBNAIL_QUALITIES: tuple[int, ...] = (85, 70, 55)
OUTRO_BUILTIN_SIZE: int = 720

VIDEO_FPS: int = 30
CIRCLE_FPS: int = 30
GIF_FPS: int = 24

FFMPEG_PRESET: str = "veryfast"
FFMPEG_PREVIEW_PRESET: str = "ultrafast"
VIDEO_CRF: int = 23
CIRCLE_CRF: int = 25
GIF_CRF: int = 25
GIF_CONCAT_CRF: int = 24
PREVIEW_CRF: int = 26

CIRCLE_MAX_DURATION_SEC: float = 59.5
CIRCLE_WARN_DURATION_SEC: float = 60.5
GIF_MAX_DURATION_SEC: float = 30.0
GIF_WARN_DURATION_SEC: float = 30.5
VIDEO_PREVIEW_DURATION_SEC: float = 5.0

# ── Audio Encoding Quality ────────────────────────────────────────────────────
MP3_BITRATE: str = "256k"
AAC_BITRATE: str = "128k"
OPUS_MONO_BITRATE: str = "64k"
OPUS_STEREO_BITRATE: str = "96k"
AUDIO_SAMPLE_RATE: int = 44100
OPUS_SAMPLE_RATE: int = 48000

# ── Effect Bounds & Defaults ──────────────────────────────────────────────────
SPEED_MIN: float = 0.5
SPEED_MAX: float = 2.0
MIN_TRIM_DURATION_SEC: float = 0.5

BASSBOOST_MIN: int = 100
BASSBOOST_MAX: int = 1000
BASSBOOST_DEFAULT: int = 300
BASSBOOST_FREQ_MIN: int = 30
BASSBOOST_FREQ_MAX: int = 250

DEFAULT_FADE_SEC: float = 2.0
MIN_FADE_SEC: float = 0.2
FADE_STEP_PRESETS: tuple[float, ...] = (1.0, 2.0, 3.0, 5.0)
UNDERWATER_ANTICLICK_SEC: float = 0.03

STRETCH_RATIO_MIN: float = 0.2
STRETCH_RATIO_MAX: float = 5.0
STRETCH_MULT_MIN: float = 0.25
STRETCH_MULT_MAX: float = 4.0
SCALE_MIN_PX: int = 16

# ── Telegram Bot API, Polling & UI ────────────────────────────────────────────
POLLING_TIMEOUT_SEC: int = 25
POLLING_RETRY_DELAY_SEC: float = 3.0
HTTP_TIMEOUT_SEC: float = 120.0
MEDIA_UPLOAD_TIMEOUT_SEC: float = 300.0
API_MAX_RETRIES: int = 2
HTTP_CONNECTION_LIMIT: int = 30
DOWNLOAD_CHUNK_BYTES: int = 65_536

PROGRESS_EDIT_INTERVAL_SEC: float = 1.2
CHAT_ACTION_INTERVAL_SEC: float = 4.5
PROGRESS_BAR_WIDTH: int = 16

FILES_PAGE_SIZE: int = 8
OUTROS_PAGE_SIZE: int = 8
MAX_TAG_TEXT_LEN: int = 120
MAX_FILENAME_LEN: int = 80
