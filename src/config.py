from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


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

    @classmethod
    def load(cls, env_file: Path | None = None) -> "Config":
        load_dotenv(env_file or (BASE_DIR / ".env"))
        token = os.getenv("BOT_TOKEN", "").strip()
        api_url = os.getenv("BOT_API_URL", "https://api.telegram.org").rstrip("/")
        storage_raw = os.getenv("STORAGE_DIR", "./data").strip()
        storage_dir = Path(storage_raw)
        if not storage_dir.is_absolute():
            storage_dir = (BASE_DIR / storage_dir).resolve()

        files_dir = storage_dir / "files"
        tmp_dir = storage_dir / "tmp"
        outros_dir = BASE_DIR / "assets" / "outros"
        builtin_outros_dir = storage_dir / "outros_builtin"
        db_path = storage_dir / "bot.db"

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
            max_files_per_user=int(os.getenv("MAX_FILES_PER_USER", "30")),
            max_download_mb=int(os.getenv("MAX_DOWNLOAD_MB", "20")),
            log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        )
