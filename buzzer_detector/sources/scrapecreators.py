"""Sumber cadangan: jasa scraping ScrapeCreators (berbayar per permintaan).

Dipakai untuk TikTok (tidak ada API publik resmi), dan sebagai cadangan untuk
Instagram/X/Threads/YouTube jika API resmi belum dikonfigurasi atau tidak bisa
membaca akun tersebut. Catatan: scraping bertentangan dengan ketentuan layanan
sebagian platform dan bisa berhenti berfungsi sewaktu-waktu.

Jalur endpoint bisa diganti tanpa mengubah kode lewat env
SCRAPECREATORS_ENDPOINTS (JSON), contoh:
  {"tiktok": {"posts": "/v3/tiktok/profile/videos"}}
"""

from __future__ import annotations

import json
import os
import re

import httpx

from . import extract as ex
from .base import AccountData, Capabilities, Post, Profile, SourceError, get_json

BASE = "https://api.scrapecreators.com"
SERVICE = "ScrapeCreators"
MAX_PAGES = 4

ENDPOINTS: dict[str, dict] = {
    "tiktok": {"profile": "/v1/tiktok/profile", "posts": "/v3/tiktok/profile/videos",
               "param": "handle", "cursor_param": "max_cursor", "posts_extra": {"sort_by": "latest"}},
    "instagram": {"profile": "/v1/instagram/profile", "posts": "/v2/instagram/user/posts",
                  "param": "handle", "cursor_param": "next_max_id"},
    # X publik hanya memberi ~100 tweet TERPOPULER (bukan terbaru) dan tanpa halaman berikutnya.
    "x": {"profile": "/v1/twitter/profile", "posts": "/v1/twitter/user-tweets",
          "param": "handle", "cursor_param": "cursor", "max_pages": 1, "chronological": False},
    # Threads publik hanya memberi ~20-30 posting terakhir.
    "threads": {"profile": "/v1/threads/profile", "posts": "/v1/threads/user/posts",
                "param": "handle", "cursor_param": "cursor"},
    "youtube": {"profile": "/v1/youtube/channel", "posts": "/v1/youtube/channel-videos",
                "param": "handle", "cursor_param": "continuationToken", "posts_extra": {"sort": "latest"},
                "id_param": "channelId", "id_pattern": r"UC[\w-]{22}"},
}

PROFILE_URL = {
    "tiktok": "https://www.tiktok.com/@{u}", "instagram": "https://www.instagram.com/{u}/",
    "x": "https://x.com/{u}", "threads": "https://www.threads.com/@{u}", "youtube": "https://www.youtube.com/@{u}",
}


def endpoints(platform: str) -> dict:
    conf = dict(ENDPOINTS[platform])
    override = os.environ.get("SCRAPECREATORS_ENDPOINTS")
    if override:
        try:
            conf.update(json.loads(override).get(platform, {}))
        except (ValueError, AttributeError):
            pass
    return conf


def _classify(msg: str, status: int | None, username: str) -> SourceError | None:
    """Petakan pesan kesalahan ScrapeCreators ke jenis kesalahan yang tepat."""
    low = msg.lower()
    if "private" in low:
        return SourceError(f"Akun @{username} privat; postingannya tidak bisa dibaca.", "private", msg, status)
    if "age restricted" in low or "age-restricted" in low:
        return SourceError(f"Akun @{username} dibatasi usia; tidak bisa dibaca tanpa login.", "unsupported",
                           msg, status)
    if "restricted" in low or "unavailable" in low or "suspended" in low or "banned" in low:
        return SourceError(f"Akun @{username} dibatasi atau tidak tersedia untuk publik.", "unsupported",
                           msg, status)
    if ("not found" in low or "doesn't exist" in low or "does not exist" in low or "not_found" in low
            or "no user" in low):
        return SourceError(f"Akun @{username} tidak ditemukan.", "not_found", msg, status)
    if "credit" in low:
        return SourceError(f"Kredit {SERVICE} habis. Isi ulang di dasbor ScrapeCreators.", "rate_limited", msg,
                           status)
    if status == 401 or "api key" in low or "unauthorized" in low or "invalid key" in low:
        return SourceError("SCRAPECREATORS_API_KEY ditolak. Periksa kembali kuncinya.", "auth", msg, status)
    return None


def _check_payload(payload, username: str, platform: str) -> None:
    if not isinstance(payload, dict):
        raise SourceError(f"Respons {SERVICE} tidak dikenali.", "upstream", str(payload)[:300])
    status = payload.get("errorStatus") or payload.get("statusCode")
    status = status if isinstance(status, int) and not isinstance(status, bool) else None
    failed = payload.get("success") is False or bool(payload.get("error")) or (status is not None and status >= 400)
    if failed:
        parts = [payload.get(k) for k in ("error", "message", "errorMessage")]
        msg = ": ".join(str(x) for x in parts if isinstance(x, str) and x) or str(payload)[:300]
        raise _classify(msg, status, username) or SourceError(f"{SERVICE} gagal membaca akun.", "upstream", msg,
                                                              status)


async def _get(client, url, params, headers, username):
    try:
        return await get_json(client, url, params=params, headers=headers, service=SERVICE)
    except SourceError as e:
        # Gangguan server (5xx) jangan ditafsirkan sebagai status akun ("Service Unavailable").
        if e.status is not None and e.status < 500:
            better = _classify(e.detail or "", e.status, username)
            if better is not None:
                raise better from e
        raise


def _id(v):
    return v if isinstance(v, (str, int)) and not isinstance(v, bool) and v != "" else None


def parse_profile(payload: dict, platform: str, username: str) -> Profile:
    skip = ex.POST_CONTAINERS
    f = lambda aliases, acc: ex.find_first(payload, aliases, acc, skip=skip)  # noqa: E731
    created = f(ex.CREATED, ex.as_time)
    avatar = f(ex.AVATAR, ex.as_url) or ""
    uname = f(ex.USERNAME, ex.as_nonempty_text) or f(ex.PROFILE_LINK, ex.as_handle_from_url) or username
    uname = uname.lstrip("@")
    return Profile(
        platform=platform, username=uname, display_name=f(ex.NAME, ex.as_nonempty_text) or "",
        user_id=str(f(ex.USER_ID_PREFERRED, _id) or f(ex.USER_ID, _id) or ""),
        created_at=created[0] if created else None,
        followers=f(ex.FOLLOWERS, ex.as_count), following=f(ex.FOLLOWING, ex.as_count),
        post_count=f(ex.POST_COUNT, ex.as_count), bio=f(ex.BIO, ex.as_text) or "",
        avatar_url=avatar, has_profile_photo=(bool(avatar) and "default" not in avatar.lower()) if avatar else None,
        verified=f(ex.VERIFIED, ex.as_bool), url=PROFILE_URL[platform].format(u=uname),
    )


def parse_posts(payload: dict) -> tuple[list[Post], bool]:
    """Kembalikan (posting, semua_waktu_presisi)."""
    posts, precise = [], True
    for item in ex.find_post_list(payload):
        t = ex.post_time(item)
        if not t:
            continue
        precise &= t[1]
        pid = ex.find_first(item, ex.POST_ID, lambda v: str(v) if isinstance(v, (str, int)) and not isinstance(v, bool) else None, max_depth=2)
        text = ex.find_first(item, ex.POST_TEXT, ex.as_text, max_depth=3) or ""
        posts.append(Post(
            id=pid or f"{t[0].timestamp():.0f}", created_at=t[0], text=text,
            is_repost=ex.has_repost_marker(item),
            likes=ex.find_first(item, ex.LIKES, ex.as_count, max_depth=3),
            replies=ex.find_first(item, ex.COMMENTS, ex.as_count, max_depth=3),
            reposts=ex.find_first(item, ex.SHARES, ex.as_count, max_depth=3),
            views=ex.find_first(item, ex.VIEWS, ex.as_count, max_depth=3),
            url=ex.find_first(item, ex.URL, lambda v: v if isinstance(v, str) and v.startswith("http") else None, max_depth=2),
            pinned=ex.is_pinned(item),
        ))
    return posts, precise


def next_cursor(payload: dict):
    more = ex.find_first(payload, ex.HAS_MORE, lambda v: v if isinstance(v, (bool, int)) else None, max_depth=3)
    if more is not None and not more:
        return None
    return ex.find_first(payload, ex.CURSOR, lambda v: v if isinstance(v, (str, int)) and v not in ("", 0, "0") else None,
                         max_depth=3)


MIN_UNPINNED = 3


def drop_pinned(posts: list[Post]) -> tuple[list[Post], int]:
    """Posting yang disematkan biasanya lama dan merusak statistik jarak antar-posting."""
    unpinned = [p for p in posts if not p.pinned]
    if len(unpinned) >= MIN_UNPINNED and len(unpinned) < len(posts):
        return unpinned, len(posts) - len(unpinned)
    return posts, 0


def make_fetch(platform: str):
    async def fetch(username: str, client: httpx.AsyncClient, settings, max_posts: int) -> AccountData:
        key = settings.scrapecreators_api_key
        if not key:
            raise SourceError(f"{SERVICE} belum dikonfigurasi.", "not_configured")
        conf = endpoints(platform)
        headers = {"x-api-key": key}
        ident = {conf["param"]: username}
        if conf.get("id_param") and conf.get("id_pattern") and re.fullmatch(conf["id_pattern"], username):
            ident = {conf["id_param"]: username}
        payload = await _get(client, BASE + conf["profile"], ident, headers, username)
        _check_payload(payload, username, platform)
        profile = parse_profile(payload, platform, username)
        if ex.find_first(payload, ex.PRIVATE, ex.as_bool, skip=ex.POST_CONTAINERS):
            raise SourceError(f"Akun @{profile.username} privat; postingannya tidak bisa dibaca.", "private")

        notes: list[str] = []
        posts: list[Post] = []
        precise = True
        cursor, seen = None, set()
        for _ in range(int(conf.get("max_pages", MAX_PAGES))):
            params = {**ident, **conf.get("posts_extra", {})}
            if cursor:
                params[conf["cursor_param"]] = cursor
            try:
                page = await _get(client, BASE + conf["posts"], params, headers, username)
                _check_payload(page, username, platform)
            except SourceError as e:
                if e.kind == "not_found" and not posts:
                    notes.append("Akun ini tidak punya posting publik yang bisa dibaca.")
                    break
                if e.kind == "private":
                    raise
                if posts:
                    notes.append(f"Halaman posting berikutnya gagal diambil ({e.message}); "
                                 "analisis memakai posting yang sudah terkumpul.")
                    break
                notes.append(f"Daftar posting tidak bisa diambil: {e.message}")
                break
            new, p_ok = parse_posts(page)
            new = [p for p in new if p.id not in seen]
            if not new:
                break
            precise &= p_ok
            seen.update(p.id for p in new)
            posts.extend(new)
            cursor = next_cursor(page)
            if not cursor or len(posts) >= max_posts:
                break
        posts, n_pinned = drop_pinned(posts)
        if n_pinned:
            notes.append(f"{n_pinned} posting yang disematkan (pinned) tidak ikut dihitung.")
        posts.sort(key=lambda p: p.created_at, reverse=True)
        if not precise:
            notes.append("Waktu posting hanya perkiraan (mis. '2 minggu lalu'); analisis jam aktif dinonaktifkan.")
        chronological = bool(conf.get("chronological", True))
        if not chronological:
            notes.append("Sumber scraping X hanya memberi tweet terpopuler, bukan tweet terbaru: frekuensi dan "
                         "jarak antar-posting tidak dinilai, dan retweet tidak terlihat. Pakai X API resmi "
                         "untuk analisis yang lebih lengkap.")
        if platform == "threads" and posts and len(posts) < 40:
            notes.append("Threads publik hanya memberi sekitar 20-30 posting terakhir.")

        any_likes = any(p.likes is not None for p in posts)
        caps = Capabilities(
            followers=profile.followers is not None, following=profile.following is not None,
            created_at=profile.created_at is not None, likes=any_likes,
            reposts=platform == "threads" or (platform == "x" and chronological),
            chronological=chronological, profile_photo=profile.has_profile_photo is not None,
            hashtag_signal=platform in ("x", "threads"), precise_time=precise,
        )
        return AccountData(profile=profile, posts=posts[:max_posts], source_id=f"scrapecreators_{platform}",
                           source_label=f"{SERVICE} (scraping)", official=False, capabilities=caps, notes=notes)

    return fetch
