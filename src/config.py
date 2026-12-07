from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

import settings


BASE_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Config:
    bot_token: str
    bot_api_url: str
    storage_dir: Path
    db_path: Path
    files_dir: Path
    tmp_dir: Path
    outros_dir: Path
    builtin_outros_dir: Path
    max_files_per_user: int
    max_download_mb: int
    log_level: str
    max_concurrent_renders: int = settings.DEFAULT_MAX_CONCURRENT_RENDERS
    session_ttl_hours: int = settings.DEFAULT_SESSION_TTL_HOURS

    @classmethod
    def load(cls, env_file: Path | None = None) -> "Config":
        load_dotenv(env_file or (BASE_DIR / ".env"))
        token = os.getenv("BOT_TOKEN", "").strip()
        api_url = os.getenv("BOT_API_URL", settings.DEFAULT_BOT_API_URL).rstrip("/")
        storage_raw = os.getenv("STORAGE_DIR", settings.DEFAULT_STORAGE_DIR).strip()
        storage_dir = Path(storage_raw)
        if not storage_dir.is_absolute():
            storage_dir = (BASE_DIR / storage_dir).resolve()

        files_dir = storage_dir / "files"
        tmp_dir = storage_dir / "tmp"
        outros_dir = BASE_DIR.joinpath(*settings.OUTROS_DIR_REL)
        builtin_outros_dir = storage_dir / settings.BUILTIN_OUTROS_SUBDIR
        db_path = storage_dir / settings.DB_FILENAME

        for d in (storage_dir, files_dir, tmp_dir, outros_dir, builtin_outros_dir):
            d.mkdir(parents=True, exist_ok=True)

        return cls(
            bot_token=token,
            bot_api_url=api_url,
            storage_dir=storage_dir,
            db_path=db_path,
            files_dir=files_dir,
            tmp_dir=tmp_dir,
            outros_dir=outros_dir,
            builtin_outros_dir=builtin_outros_dir,
            max_files_per_user=int(os.getenv("MAX_FILES_PER_USER", str(settings.DEFAULT_MAX_FILES_PER_USER))),
            max_download_mb=int(os.getenv("MAX_DOWNLOAD_MB", str(settings.DEFAULT_MAX_DOWNLOAD_MB))),
            log_level=os.getenv("LOG_LEVEL", settings.DEFAULT_LOG_LEVEL).upper(),
            max_concurrent_renders=max(
                1,
                int(os.getenv("MAX_CONCURRENT_RENDERS", str(settings.DEFAULT_MAX_CONCURRENT_RENDERS))),
            ),
            session_ttl_hours=max(
                1,
                int(os.getenv("SESSION_TTL_HOURS", str(settings.DEFAULT_SESSION_TTL_HOURS))),
            ),
        )
