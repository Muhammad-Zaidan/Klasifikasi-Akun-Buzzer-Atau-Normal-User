"""YouTube Data API v3 resmi. Perlu YOUTUBE_API_KEY (gratis, kuota 10.000 unit/hari).

Input yang diterima: @handle, handle, atau channel ID (UC...).
Biaya kuota per analisis: ~1 (channel) + 1 per 50 video (daftar) + 1 per 50 video (statistik).
"""

from __future__ import annotations

import re

import httpx

from .base import AccountData, Capabilities, Post, Profile, SourceError, get_json, parse_time, to_int

API = "https://www.googleapis.com/youtube/v3"
SERVICE = "YouTube Data API"


async def _yt(client, path, params, key):
    try:
        # Kunci dikirim lewat header (bukan ?key=) agar tidak tercatat di log URL.
        return await get_json(client, f"{API}/{path}", params=params, headers={"X-goog-api-key": key},
                              service=SERVICE)
    except SourceError as e:
        d = (e.detail or "").lower()
        if "quota" in d:
            raise SourceError("Kuota harian YouTube Data API habis.", "rate_limited", e.detail) from e
        if "api key not valid" in d or "keyinvalid" in d or "api_key_invalid" in d:
            raise SourceError("YOUTUBE_API_KEY tidak valid.", "auth", e.detail) from e
        raise


async def fetch(username: str, client: httpx.AsyncClient, settings, max_posts: int) -> AccountData:
    key = settings.youtube_api_key
    if not key:
        raise SourceError("YouTube Data API belum dikonfigurasi.", "not_configured")

    part = "snippet,statistics,contentDetails"
    if re.fullmatch(r"UC[\w-]{22}", username):
        attempts = [{"id": username}]
    else:
        h = username.lstrip("@")
        attempts = [{"forHandle": "@" + h}, {"forUsername": h}]
    channel = None
    for a in attempts:
        res = await _yt(client, "channels", {"part": part, **a}, key)
        if res.get("items"):
            channel = res["items"][0]
            break
    if channel is None:
        raise SourceError(f"Channel '{username}' tidak ditemukan di YouTube.", "not_found")

    sn, st = channel.get("snippet", {}), channel.get("statistics", {})
    thumbs = sn.get("thumbnails", {})
    avatar = (thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}).get("url", "")
    hidden = bool(st.get("hiddenSubscriberCount"))
    handle = (sn.get("customUrl") or username).lstrip("@")
    profile = Profile(
        platform="youtube", username=handle, display_name=sn.get("title", ""), user_id=channel.get("id", ""),
        created_at=parse_time(sn.get("publishedAt")),
        followers=None if hidden else to_int(st.get("subscriberCount")), following=None,
        post_count=to_int(st.get("videoCount")), bio=sn.get("description", ""), avatar_url=avatar,
        has_profile_photo=bool(avatar), verified=None, url=f"https://www.youtube.com/@{handle}",
    )
    notes = ["Jumlah subscriber disembunyikan pemilik channel."] if hidden else []

    uploads = channel.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")
    items, token = [], None
    while uploads and len(items) < max_posts:
        params = {"part": "snippet,contentDetails", "playlistId": uploads, "maxResults": 50}
        if token:
            params["pageToken"] = token
        try:
            res = await _yt(client, "playlistItems", params, key)
        except SourceError as e:
            if e.kind == "not_found":  # channel tanpa video publik
                break
            raise
        items.extend(res.get("items", []))
        token = res.get("nextPageToken")
        if not token:
            break
    items = items[:max_posts]

    stats: dict[str, dict] = {}
    ids = [it.get("contentDetails", {}).get("videoId") for it in items]
    ids = [i for i in ids if i]
    for i in range(0, len(ids), 50):
        res = await _yt(client, "videos", {"part": "statistics", "id": ",".join(ids[i:i + 50])}, key)
        for v in res.get("items", []):
            stats[v["id"]] = v.get("statistics", {})

    posts = []
    for it in items:
        cd, s = it.get("contentDetails", {}), it.get("snippet", {})
        vid = cd.get("videoId")
        ts = parse_time(cd.get("videoPublishedAt") or s.get("publishedAt"))
        if not vid or not ts:
            continue
        vs = stats.get(vid, {})
        posts.append(Post(
            id=vid, created_at=ts, text=(s.get("title", "") + "\n" + (s.get("description") or "")[:500]).strip(),
            likes=to_int(vs.get("likeCount")), replies=to_int(vs.get("commentCount")), reposts=None,
            views=to_int(vs.get("viewCount")), url=f"https://www.youtube.com/watch?v={vid}",
        ))
    caps = Capabilities(following=False, reposts=False, followers=not hidden, hashtag_signal=False)
    return AccountData(profile=profile, posts=posts, source_id="youtube_api", source_label="YouTube Data API resmi",
                       official=True, capabilities=caps, notes=notes)
