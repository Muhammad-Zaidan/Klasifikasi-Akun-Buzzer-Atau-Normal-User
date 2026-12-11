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

import httpx

from . import extract as ex
from .base import AccountData, Capabilities, Post, Profile, SourceError, get_json

BASE = "https://api.scrapecreators.com"
SERVICE = "ScrapeCreators"
MAX_PAGES = 4

ENDPOINTS: dict[str, dict] = {
    "tiktok": {"profile": "/v1/tiktok/profile", "posts": "/v3/tiktok/profile/videos",
               "param": "handle", "cursor_param": "max_cursor"},
    "instagram": {"profile": "/v1/instagram/profile", "posts": "/v2/instagram/user/posts",
                  "param": "handle", "cursor_param": "next_max_id"},
    "x": {"profile": "/v1/twitter/profile", "posts": "/v1/twitter/user-tweets",
          "param": "handle", "cursor_param": "cursor"},
    "threads": {"profile": "/v1/threads/profile", "posts": "/v1/threads/user/posts",
                "param": "handle", "cursor_param": "cursor"},
    "youtube": {"profile": "/v1/youtube/channel", "posts": "/v1/youtube/channel-videos",
                "param": "handle", "cursor_param": "continuationToken"},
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


def _check_payload(payload, username: str, platform: str) -> None:
    if not isinstance(payload, dict):
        raise SourceError(f"Respons {SERVICE} tidak dikenali.", "upstream", str(payload)[:300])
    if payload.get("success") is False or payload.get("error"):
        msg = str(payload.get("message") or payload.get("error") or "")
        low = msg.lower()
        if "not found" in low or "doesn't exist" in low or "does not exist" in low:
            raise SourceError(f"Akun @{username} tidak ditemukan.", "not_found", msg)
        if "private" in low:
            raise SourceError(f"Akun @{username} privat.", "private", msg)
        if "credit" in low:
            raise SourceError(f"Kredit {SERVICE} habis.", "rate_limited", msg)
        raise SourceError(f"{SERVICE} gagal membaca akun.", "upstream", msg)


def parse_profile(payload: dict, platform: str, username: str) -> Profile:
    skip = ex.POST_CONTAINERS
    f = lambda aliases, acc: ex.find_first(payload, aliases, acc, skip=skip)  # noqa: E731
    created = f(ex.CREATED, ex.as_time)
    avatar = f(ex.AVATAR, ex.as_url) or ""
    uname = f(ex.USERNAME, ex.as_nonempty_text) or username
    uname = uname.lstrip("@")
    return Profile(
        platform=platform, username=uname, display_name=f(ex.NAME, ex.as_nonempty_text) or "",
        user_id=str(f(ex.USER_ID, lambda v: v if isinstance(v, (str, int)) and not isinstance(v, bool) else None) or ""),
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
        t = ex.find_first(item, ex.POST_TIME, ex.as_time, max_depth=3)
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
        ))
    return posts, precise


def next_cursor(payload: dict):
    more = ex.find_first(payload, ex.HAS_MORE, lambda v: v if isinstance(v, (bool, int)) else None, max_depth=3)
    if more is not None and not more:
        return None
    return ex.find_first(payload, ex.CURSOR, lambda v: v if isinstance(v, (str, int)) and v not in ("", 0, "0") else None,
                         max_depth=3)


def make_fetch(platform: str):
    async def fetch(username: str, client: httpx.AsyncClient, settings, max_posts: int) -> AccountData:
        key = settings.scrapecreators_api_key
        if not key:
            raise SourceError(f"{SERVICE} belum dikonfigurasi.", "not_configured")
        conf = endpoints(platform)
        headers = {"x-api-key": key}
        payload = await get_json(client, BASE + conf["profile"], params={conf["param"]: username},
                                 headers=headers, service=SERVICE)
        _check_payload(payload, username, platform)
        profile = parse_profile(payload, platform, username)
        if ex.find_first(payload, ex.PRIVATE, ex.as_bool, skip=ex.POST_CONTAINERS):
            raise SourceError(f"Akun @{profile.username} privat; postingannya tidak bisa dibaca.", "private")

        notes: list[str] = []
        posts: list[Post] = []
        precise = True
        cursor, seen = None, set()
        for _ in range(MAX_PAGES):
            params = {conf["param"]: username}
            if cursor:
                params[conf["cursor_param"]] = cursor
            try:
                page = await get_json(client, BASE + conf["posts"], params=params, headers=headers, service=SERVICE)
                _check_payload(page, username, platform)
            except SourceError as e:
                if posts:
                    break
                notes.append(f"Daftar posting tidak bisa diambil: {e.message}")
                break
            new, p_ok = parse_posts(page)
            precise &= p_ok
            new = [p for p in new if p.id not in seen]
            if not new:
                break
            seen.update(p.id for p in new)
            posts.extend(new)
            cursor = next_cursor(page)
            if not cursor or len(posts) >= max_posts:
                break
        if not precise:
            notes.append("Waktu posting hanya perkiraan (mis. '2 minggu lalu'); analisis jam aktif dinonaktifkan.")

        any_likes = any(p.likes is not None for p in posts)
        caps = Capabilities(
            followers=profile.followers is not None, following=profile.following is not None,
            created_at=profile.created_at is not None, likes=any_likes,
            reposts=platform in ("x", "threads"), profile_photo=profile.has_profile_photo is not None,
            hashtag_signal=platform in ("x", "threads"), precise_time=precise,
        )
        return AccountData(profile=profile, posts=posts[:max_posts], source_id=f"scrapecreators_{platform}",
                           source_label=f"{SERVICE} (scraping)", official=False, capabilities=caps, notes=notes)

    return fetch
