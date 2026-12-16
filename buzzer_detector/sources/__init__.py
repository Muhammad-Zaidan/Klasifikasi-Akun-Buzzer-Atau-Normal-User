"""Daftar platform dan urutan sumber data (API resmi dulu, lalu cadangan)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Awaitable, Callable

import httpx

from . import demo, meta_api, scrapecreators, x_api, youtube_api
from .base import AccountData, SourceError

Fetch = Callable[..., Awaitable[AccountData]]
log = logging.getLogger(__name__)


@dataclass
class SourceDef:
    id: str
    label: str
    official: bool
    fetch: Fetch
    configured: Callable[[object], bool]


def _sc(platform: str) -> SourceDef:
    return SourceDef(f"scrapecreators_{platform}", "ScrapeCreators (scraping)", False,
                     scrapecreators.make_fetch(platform), lambda s: bool(s.scrapecreators_api_key))


PLATFORMS: dict[str, dict] = {
    "instagram": {"label": "Instagram", "sources": [
        SourceDef("instagram_api", "Instagram Graph API", True, meta_api.fetch_instagram,
                  lambda s: bool(s.ig_access_token and s.ig_user_id)),
        _sc("instagram")]},
    "tiktok": {"label": "TikTok", "sources": [_sc("tiktok")]},
    "x": {"label": "X / Twitter", "sources": [
        SourceDef("x_api", "X API", True, x_api.fetch, lambda s: bool(s.x_bearer_token)), _sc("x")]},
    "youtube": {"label": "YouTube", "sources": [
        SourceDef("youtube_api", "YouTube Data API", True, youtube_api.fetch, lambda s: bool(s.youtube_api_key)),
        _sc("youtube")]},
    "threads": {"label": "Threads", "sources": [
        SourceDef("threads_api", "Threads API", True, meta_api.fetch_threads, lambda s: bool(s.threads_access_token)),
        _sc("threads")]},
    "demo": {"label": "Demo", "sources": [
        SourceDef("demo", "Data contoh", True, demo.fetch, lambda s: True)]},
}

# Kesalahan yang pasti berlaku di sumber mana pun -> jangan buang kuota mencoba sumber lain.
DEFINITIVE_NOT_FOUND = {"x_api", "youtube_api", "demo"}


def platform_status(settings) -> list[dict]:
    out = []
    for pid, p in PLATFORMS.items():
        srcs = [{"id": s.id, "label": s.label, "official": s.official, "configured": s.configured(settings)}
                for s in p["sources"]]
        out.append({"id": pid, "label": p["label"], "sources": srcs,
                    "available": any(s["configured"] for s in srcs)})
    return out


async def fetch_account(platform: str, username: str, settings, client: httpx.AsyncClient,
                        max_posts: int | None = None) -> tuple[AccountData, list[dict]]:
    """Coba sumber satu per satu. Kembalikan (data, log percobaan)."""
    if platform not in PLATFORMS:
        raise SourceError(f"Platform '{platform}' tidak dikenal.", "invalid")
    max_posts = max_posts or settings.max_posts
    attempts: list[dict] = []
    last: SourceError | None = None
    for src in PLATFORMS[platform]["sources"]:
        if not src.configured(settings):
            attempts.append({"source": src.label, "status": "skipped", "message": "API key belum diisi"})
            continue
        try:
            try:
                data = await src.fetch(username, client, settings, max_posts)
            except SourceError:
                raise
            except Exception as e:  # bug parser / bentuk respons tak terduga: coba sumber berikutnya
                log.exception("Sumber %s gagal secara tak terduga untuk %s", src.id, username)
                raise SourceError(f"{src.label} mengembalikan data yang tidak bisa dibaca.", "upstream",
                                  type(e).__name__) from e
            attempts.append({"source": src.label, "status": "ok", "message": f"{len(data.posts)} posting"})
            return data, attempts
        except SourceError as e:
            attempts.append({"source": src.label, "status": "error", "message": e.message, "kind": e.kind})
            last = e
            # Akun privat / input salah / akun pasti tidak ada -> sumber lain juga akan gagal.
            if e.kind in ("private", "invalid") or (e.kind == "not_found" and src.id in DEFINITIVE_NOT_FOUND):
                break
    if last is None:
        label = PLATFORMS[platform]["label"]
        hint = "Isi SCRAPECREATORS_API_KEY" if platform == "tiktok" else \
            "Isi API key resminya atau SCRAPECREATORS_API_KEY"
        err = SourceError(f"Belum ada sumber data untuk {label}. {hint} di file .env (lihat PANDUAN_API.md), "
                          "atau gunakan tab 'Unggah data'.", "not_configured")
        err.attempts = attempts  # type: ignore[attr-defined]
        raise err
    last.attempts = attempts  # type: ignore[attr-defined]
    raise last
