"""Instagram (Business Discovery) dan Threads (profile discovery) via API resmi Meta.

Instagram: perlu IG_ACCESS_TOKEN + IG_USER_ID (ID akun Instagram bisnis/kreator MILIKMU).
           Hanya bisa membaca akun target yang juga akun bisnis/kreator.
Threads  : perlu THREADS_ACCESS_TOKEN dengan izin threads_basic + threads_profile_discovery.
           Hanya profil publik dengan >= 100 follower.
"""

from __future__ import annotations

import httpx

from .base import AccountData, Capabilities, Post, Profile, SourceError, get_json, parse_time, to_int

IG_MEDIA_FIELDS = "id,caption,timestamp,like_count,comments_count,media_type,permalink"
IG_USER_FIELDS = "id,username,name,biography,profile_picture_url,followers_count,follows_count,media_count"


def _graph_error(e: SourceError, service: str, username: str, platform: str) -> SourceError:
    d = (e.detail or "").lower()
    if "access token" in d or "oauth" in d or "session has expired" in d:
        return SourceError(f"Token {service} tidak valid atau kedaluwarsa.", "auth", e.detail)
    if "permission" in d or "not authorized" in d:
        return SourceError(f"Token {service} tidak punya izin yang dibutuhkan.", "auth", e.detail)
    if "limit" in d and ("request" in d or "rate" in d):
        return SourceError(f"Batas permintaan {service} tercapai.", "rate_limited", e.detail)
    if platform == "instagram" and e.kind in ("upstream", "not_found"):
        return SourceError(
            f"@{username} tidak ditemukan, atau bukan akun bisnis/kreator (Business Discovery hanya bisa "
            "membaca akun bisnis/kreator).", "unsupported", e.detail)
    if platform == "threads" and e.kind in ("upstream", "not_found"):
        return SourceError(
            f"Profil Threads @{username} tidak ditemukan, privat, atau follower-nya < 100.", "unsupported", e.detail)
    return e


async def fetch_instagram(username: str, client: httpx.AsyncClient, settings, max_posts: int) -> AccountData:
    if not (settings.ig_access_token and settings.ig_user_id):
        raise SourceError("Instagram Graph API belum dikonfigurasi.", "not_configured")
    url = f"https://graph.facebook.com/{settings.graph_api_version}/{settings.ig_user_id}"
    service = "Instagram Graph API"

    media, bd, after = [], None, None
    while True:
        media_part = f"media.limit(50){{{IG_MEDIA_FIELDS}}}" if not after else \
            f"media.after({after}).limit(50){{{IG_MEDIA_FIELDS}}}"
        fields = f"business_discovery.username({username}){{{IG_USER_FIELDS},{media_part}}}"
        try:
            res = await get_json(client, url, params={"fields": fields, "access_token": settings.ig_access_token},
                                 service=service)
        except SourceError as e:
            raise _graph_error(e, service, username, "instagram") from e
        page = res.get("business_discovery") or {}
        if bd is None:
            bd = page
        m = page.get("media") or {}
        media.extend(m.get("data", []))
        after = ((m.get("paging") or {}).get("cursors") or {}).get("after")
        if not after or len(media) >= max_posts or not m.get("data"):
            break
    if not bd:
        raise SourceError(f"@{username} tidak ditemukan di Instagram.", "not_found")

    avatar = bd.get("profile_picture_url", "")
    profile = Profile(
        platform="instagram", username=bd.get("username", username), display_name=bd.get("name", ""),
        user_id=bd.get("id", ""), created_at=None, followers=to_int(bd.get("followers_count")),
        following=to_int(bd.get("follows_count")), post_count=to_int(bd.get("media_count")),
        bio=bd.get("biography", ""), avatar_url=avatar, has_profile_photo=bool(avatar),
        url=f"https://www.instagram.com/{bd.get('username', username)}/",
    )
    posts, hidden_likes = [], 0
    for it in media[:max_posts]:
        ts = parse_time(it.get("timestamp"))
        if not ts:
            continue
        if "like_count" not in it:
            hidden_likes += 1
        posts.append(Post(id=it.get("id", ""), created_at=ts, text=it.get("caption", "") or "",
                          likes=to_int(it.get("like_count")), replies=to_int(it.get("comments_count")),
                          url=it.get("permalink")))
    notes = ["Instagram tidak memberikan tanggal pembuatan akun."]
    if hidden_likes:
        notes.append(f"{hidden_likes} posting menyembunyikan jumlah like.")
    caps = Capabilities(created_at=False, reposts=False, hashtag_signal=False,
                        likes=hidden_likes < max(1, len(posts)) / 2)
    return AccountData(profile=profile, posts=posts, source_id="instagram_api",
                       source_label="Instagram Graph API resmi", official=True, capabilities=caps, notes=notes)


THREADS_PROFILE_FIELDS = [
    "username,name,profile_picture_url,biography,is_verified,follower_count",
    "username,name,threads_profile_picture_url,threads_biography,is_verified",
    None,  # biarkan API memilih field default
]
THREADS_POST_FIELDS = ["id,text,timestamp,media_type,permalink,is_quote_post,username", "id,text,timestamp", None]


async def _threads_get(client, url, params, field_options, service, username):
    last = None
    for f in field_options:
        p = dict(params)
        if f:
            p["fields"] = f
        try:
            return await get_json(client, url, params=p, service=service)
        except SourceError as e:
            last = e
            # Field tidak dikenal -> coba susunan field lain. Kesalahan lain langsung dilempar.
            if "field" not in (e.detail or "").lower():
                raise _graph_error(e, service, username, "threads") from e
    raise _graph_error(last, service, username, "threads")


async def fetch_threads(username: str, client: httpx.AsyncClient, settings, max_posts: int) -> AccountData:
    if not settings.threads_access_token:
        raise SourceError("Threads API belum dikonfigurasi.", "not_configured")
    base = f"https://graph.threads.net/{settings.threads_api_version}"
    service = "Threads API"
    auth = {"access_token": settings.threads_access_token}

    u = await _threads_get(client, f"{base}/profile_lookup", {"username": username, **auth},
                           THREADS_PROFILE_FIELDS, service, username)
    if isinstance(u, dict) and "data" in u and isinstance(u["data"], dict):
        u = u["data"]
    avatar = u.get("profile_picture_url") or u.get("threads_profile_picture_url") or ""
    profile = Profile(
        platform="threads", username=u.get("username", username), display_name=u.get("name", ""),
        user_id=str(u.get("id", "")), followers=to_int(u.get("follower_count")), following=None,
        bio=u.get("biography") or u.get("threads_biography") or "", avatar_url=avatar,
        has_profile_photo=bool(avatar) if avatar else None, verified=u.get("is_verified"),
        url=f"https://www.threads.com/@{u.get('username', username)}",
    )

    posts, after = [], None
    while len(posts) < max_posts:
        params = {"username": username, "limit": 50, **auth}
        if after:
            params["after"] = after
        page = await _threads_get(client, f"{base}/profile_posts", params, THREADS_POST_FIELDS, service, username)
        for t in page.get("data", []) or []:
            ts = parse_time(t.get("timestamp"))
            if not ts:
                continue
            posts.append(Post(id=str(t.get("id")), created_at=ts, text=t.get("text", "") or "",
                              is_repost=t.get("media_type") == "REPOST_FACADE", url=t.get("permalink")))
        after = ((page.get("paging") or {}).get("cursors") or {}).get("after")
        if not after or not page.get("data"):
            break
    caps = Capabilities(following=False, created_at=False, likes=False, profile_photo=bool(avatar),
                        followers=profile.followers is not None)
    notes = ["Threads API tidak memberikan tanggal pembuatan akun, following, dan like per posting."]
    return AccountData(profile=profile, posts=posts[:max_posts], source_id="threads_api",
                       source_label="Threads API resmi", official=True, capabilities=caps, notes=notes)
