"""X (Twitter) API v2 resmi. Perlu X_BEARER_TOKEN (paket berbayar untuk baca data)."""

from __future__ import annotations

import re

import httpx

from .base import AccountData, Capabilities, Post, Profile, SourceError, get_json, parse_time, to_int

API = "https://api.x.com/2"
SERVICE = "X API"


def _check_errors(payload: dict, username: str) -> None:
    if isinstance(payload, dict) and "data" not in payload and payload.get("errors"):
        err = payload["errors"][0]
        title = (err.get("title") or "").lower()
        detail = err.get("detail") or err.get("message") or str(err)
        if "not found" in title or "could not find" in detail.lower():
            raise SourceError(f"Akun @{username} tidak ditemukan di X.", "not_found", detail)
        if "suspend" in detail.lower():
            raise SourceError(f"Akun @{username} ditangguhkan (suspended) oleh X.", "not_found", detail)
        if "authoriz" in title or "forbidden" in title:
            raise SourceError("Akun ini dikunci (protected).", "private", detail)
        raise SourceError("X API mengembalikan kesalahan.", "upstream", detail)


async def fetch(username: str, client: httpx.AsyncClient, settings, max_posts: int) -> AccountData:
    if not settings.x_bearer_token:
        raise SourceError("X API belum dikonfigurasi.", "not_configured")
    headers = {"Authorization": f"Bearer {settings.x_bearer_token}"}

    payload = await get_json(
        client, f"{API}/users/by/username/{username}",
        params={"user.fields": "created_at,description,profile_image_url,public_metrics,verified,verified_type,protected"},
        headers=headers, service=SERVICE,
    )
    _check_errors(payload, username)
    u = payload["data"]
    m = u.get("public_metrics", {})
    avatar = u.get("profile_image_url", "")
    profile = Profile(
        platform="x", username=u.get("username", username), display_name=u.get("name", ""),
        user_id=u.get("id", ""), created_at=parse_time(u.get("created_at")),
        followers=to_int(m.get("followers_count")), following=to_int(m.get("following_count")),
        post_count=to_int(m.get("tweet_count")), bio=u.get("description", ""), avatar_url=avatar,
        has_profile_photo=bool(avatar) and "default_profile_images" not in avatar,
        verified=bool(u.get("verified")) or u.get("verified_type") not in (None, "none"),
        url=f"https://x.com/{u.get('username', username)}",
    )
    if u.get("protected"):
        raise SourceError(f"Akun @{username} dikunci (protected); postingannya tidak bisa dibaca.", "private")

    posts: list[Post] = []
    token = None
    while len(posts) < max_posts:
        params = {"max_results": 100, "tweet.fields": "created_at,public_metrics,referenced_tweets,entities"}
        if token:
            params["pagination_token"] = token
        page = await get_json(client, f"{API}/users/{profile.user_id}/tweets", params=params,
                              headers=headers, service=SERVICE)
        for t in page.get("data", []) or []:
            ts = parse_time(t.get("created_at"))
            if not ts:
                continue
            pm = t.get("public_metrics", {})
            refs = {r.get("type") for r in t.get("referenced_tweets", []) or []}
            posts.append(Post(
                id=t["id"], created_at=ts, text=t.get("text", ""),
                is_repost="retweeted" in refs or t.get("text", "").startswith("RT @"),
                likes=to_int(pm.get("like_count")), replies=to_int(pm.get("reply_count")),
                reposts=to_int(pm.get("retweet_count")), views=to_int(pm.get("impression_count")),
                url=f"https://x.com/{profile.username}/status/{t['id']}",
            ))
        token = (page.get("meta") or {}).get("next_token")
        if not token:
            break

    data = AccountData(profile=profile, posts=posts[:max_posts], source_id="x_api", source_label="X API resmi",
                       official=True, capabilities=Capabilities())
    if settings.x_coordination_check and posts:
        data.coordination = await coordination_check(profile.username, posts, client, headers)
    return data


def _query_phrase(text: str) -> str | None:
    t = re.sub(r"https?://\S+|@\w+|#\w+", " ", text)
    words = re.findall(r"[^\W_]+", t.lower())
    if len(words) < 8:
        return None
    return " ".join(words[:12])


async def coordination_check(username: str, posts: list[Post], client: httpx.AsyncClient, headers: dict,
                             max_queries: int = 5) -> dict:
    """Cari teks yang sama persis di akun lain (7 hari terakhir, batas X recent search).
    Memakai maksimal `max_queries` permintaan pencarian agar hemat kuota."""
    phrases, seen = [], set()
    for p in sorted(posts, key=lambda p: p.created_at, reverse=True):
        if p.is_repost:
            continue
        q = _query_phrase(p.text)
        if q and q not in seen:
            seen.add(q)
            phrases.append((q, p))
        if len(phrases) >= max_queries:
            break
    matches = []
    for phrase, post in phrases:
        try:
            res = await get_json(client, f"{API}/tweets/search/recent", headers=headers, service=SERVICE, params={
                "query": f'"{phrase}" -from:{username} -is:retweet', "max_results": 25,
                "tweet.fields": "created_at,author_id", "expansions": "author_id", "user.fields": "username",
            })
        except SourceError as e:
            return {"available": False, "note": f"Pencarian teks serupa gagal: {e.message}", "matches": matches}
        users = {u["id"]: u.get("username") for u in (res.get("includes") or {}).get("users", [])}
        others = []
        for t in res.get("data", []) or []:
            ts = parse_time(t.get("created_at"))
            others.append({
                "username": users.get(t.get("author_id"), t.get("author_id")),
                "created_at": ts.isoformat() if ts else None,
                "minutes_apart": round(abs((ts - post.created_at).total_seconds()) / 60) if ts else None,
                "url": f"https://x.com/i/status/{t['id']}",
            })
        if others:
            matches.append({"text": post.text, "post_url": post.url, "others": others,
                            "distinct_accounts": len({o["username"] for o in others})})
    return {
        "available": True,
        "checked": len(phrases),
        "matches": matches,
        "note": "Mencari teks yang sama persis di akun lain (7 hari terakhir).",
    }
