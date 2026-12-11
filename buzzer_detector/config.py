"""Konfigurasi dari environment variable / file .env."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:  # python-dotenv opsional
    pass


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass
class Settings:
    x_bearer_token: str = field(default_factory=lambda: _env("X_BEARER_TOKEN"))
    x_coordination_check: bool = field(default_factory=lambda: _env("X_COORDINATION_CHECK", "1") == "1")
    youtube_api_key: str = field(default_factory=lambda: _env("YOUTUBE_API_KEY"))
    ig_access_token: str = field(default_factory=lambda: _env("IG_ACCESS_TOKEN"))
    ig_user_id: str = field(default_factory=lambda: _env("IG_USER_ID"))
    threads_access_token: str = field(default_factory=lambda: _env("THREADS_ACCESS_TOKEN"))
    scrapecreators_api_key: str = field(default_factory=lambda: _env("SCRAPECREATORS_API_KEY"))
    graph_api_version: str = field(default_factory=lambda: _env("GRAPH_API_VERSION", "v25.0"))
    threads_api_version: str = field(default_factory=lambda: _env("THREADS_API_VERSION", "v1.0"))
    max_posts: int = field(default_factory=lambda: int(_env("MAX_POSTS", "200")))
    default_timezone: str = field(default_factory=lambda: _env("TIMEZONE", "Asia/Jakarta"))
    cache_ttl: int = field(default_factory=lambda: int(_env("CACHE_TTL", "1800")))
    rate_limit_per_min: int = field(default_factory=lambda: int(_env("RATE_LIMIT_PER_MIN", "30")))
    http_timeout: float = field(default_factory=lambda: float(_env("HTTP_TIMEOUT", "25")))
    model_path: str = field(default_factory=lambda: _env(
        "MODEL_PATH", str(Path(__file__).resolve().parent.parent / "model.joblib")))
