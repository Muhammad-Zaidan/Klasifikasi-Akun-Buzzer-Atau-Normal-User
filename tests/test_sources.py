"""Uji adaptor platform dengan contoh respons API (tanpa jaringan)."""

import asyncio

import httpx
import pytest

from buzzer_detector import sources
from buzzer_detector.sources import meta_api, scrapecreators, x_api, youtube_api
from buzzer_detector.sources.base import SourceError, parse_time
from conftest import make_settings

run = asyncio.run


# ------------------------------------------------------------------ util
@pytest.mark.parametrize("value,expected", [
    (1700000000, "2023-11-14T22:13:20+00:00"),
    ("1700000000", "2023-11-14T22:13:20+00:00"),
    (1700000000000, "2023-11-14T22:13:20+00:00"),
    ("2024-05-01T12:34:56+0000", "2024-05-01T12:34:56+00:00"),
    ("2024-05-01T12:34:56Z", "2024-05-01T12:34:56+00:00"),
    ("2024-05-01T12:34:56.000Z", "2024-05-01T12:34:56+00:00"),
    ("Wed Oct 10 20:19:24 +0000 2018", "2018-10-10T20:19:24+00:00"),
])
def test_parse_time(value, expected):
    assert parse_time(value).isoformat() == expected


def test_parse_time_invalid():
    assert parse_time("bukan tanggal") is None
    assert parse_time(None) is None
    # YouTube API mengirim 1970-01-01 untuk @YouTube: artinya tidak diketahui, bukan umur 56 tahun.
    assert parse_time("1970-01-01T00:00:00Z") is None and parse_time(0) is None


# ------------------------------------------------------------------ X
X_USER = {"data": {"id": "42", "username": "contoh", "name": "Contoh", "created_at": "2025-01-02T03:04:05.000Z",
                   "description": "bio", "profile_image_url": "https://pbs.twimg.com/a.jpg", "protected": False,
                   "verified": False, "verified_type": "none",
                   "public_metrics": {"followers_count": 10, "following_count": 900, "tweet_count": 5000}}}


def x_tweets(start, n, next_token=None):
    data = [{"id": str(start + i), "text": ("RT @a: halo" if i % 4 == 0 else f"teks ke {i} #tag"),
             "created_at": f"2026-11-{1 + i % 28:02d}T0{i % 10}:00:00.000Z",
             "public_metrics": {"like_count": i, "reply_count": 1, "retweet_count": 2, "impression_count": 100},
             **({"referenced_tweets": [{"type": "retweeted", "id": "1"}]} if i % 4 == 0 else {})} for i in range(n)]
    return {"data": data, "meta": {"next_token": next_token} if next_token else {}}


def test_x_success_with_pagination(router):
    router.add("api.x.com", "/2/users/by/username/contoh", X_USER)
    pages = iter([x_tweets(0, 100, "abc"), x_tweets(100, 30)])
    router.add("api.x.com", "/2/users/42/tweets", handler=lambda r: httpx.Response(200, json=next(pages)))
    data = run(x_api.fetch("contoh", router.client(), make_settings(x_bearer_token="t"), 200))
    p = data.profile
    assert (p.followers, p.following, p.post_count) == (10, 900, 5000)
    assert p.created_at.year == 2025 and p.has_profile_photo
    assert len(data.posts) == 130
    assert data.posts[0].is_repost and not data.posts[1].is_repost
    assert data.posts[1].likes == 1 and data.posts[1].views == 100
    assert router.calls[2].url.params["pagination_token"] == "abc"
    assert router.calls[0].headers["authorization"] == "Bearer t"


def test_x_not_found_returns_200_with_errors(router):
    router.add("api.x.com", "/2/users/by/username/hilang",
               {"errors": [{"title": "Not Found Error", "detail": "Could not find user with username: [hilang]."}]})
    with pytest.raises(SourceError) as e:
        run(x_api.fetch("hilang", router.client(), make_settings(x_bearer_token="t"), 200))
    assert e.value.kind == "not_found"


def test_x_protected(router):
    u = {"data": {**X_USER["data"], "protected": True}}
    router.add("api.x.com", "/2/users/by/username/contoh", u)
    with pytest.raises(SourceError) as e:
        run(x_api.fetch("contoh", router.client(), make_settings(x_bearer_token="t"), 200))
    assert e.value.kind == "private"


@pytest.mark.parametrize("status,kind", [(401, "auth"), (403, "auth"), (429, "rate_limited"), (503, "upstream")])
def test_x_http_errors(router, status, kind):
    router.add("api.x.com", "/2/users/by/username/contoh", {"title": "err", "detail": "x"}, status=status)
    with pytest.raises(SourceError) as e:
        run(x_api.fetch("contoh", router.client(), make_settings(x_bearer_token="t"), 200))
    assert e.value.kind == kind


def test_x_coordination_check(router):
    router.add("api.x.com", "/2/users/by/username/contoh", X_USER)
    tweets = {"data": [{"id": "9", "text": "program ini terbukti membawa manfaat nyata bagi rakyat kecil #dukung",
                        "created_at": "2026-11-20T10:00:00.000Z", "public_metrics": {}}]}
    router.add("api.x.com", "/2/users/42/tweets", tweets)
    search = {"data": [{"id": str(i), "author_id": f"u{i}", "created_at": "2026-11-20T10:05:00.000Z"} for i in range(4)],
              "includes": {"users": [{"id": f"u{i}", "username": f"akun{i}"} for i in range(4)]}}
    router.add("api.x.com", "/2/tweets/search/recent", search)
    data = run(x_api.fetch("contoh", router.client(), make_settings(x_bearer_token="t", x_coordination_check=True), 200))
    c = data.coordination
    assert c["available"] and c["matches"][0]["distinct_accounts"] == 4
    assert c["matches"][0]["others"][0]["minutes_apart"] == 5
    q = router.calls[-1].url.params["query"]
    assert q.startswith('"program ini terbukti') and "-from:contoh" in q and "-is:retweet" in q


# ------------------------------------------------------------------ YouTube
YT_CHANNEL = {"items": [{"id": "UC" + "a" * 22, "snippet": {
    "title": "Kanal", "description": "deskripsi", "customUrl": "@kanal", "publishedAt": "2015-06-01T00:00:00Z",
    "thumbnails": {"high": {"url": "https://yt3.ggpht.com/x.jpg"}}},
    "statistics": {"subscriberCount": "12345", "videoCount": "77", "hiddenSubscriberCount": False},
    "contentDetails": {"relatedPlaylists": {"uploads": "UUabc"}}}]}


def test_youtube_success(router):
    router.add("www.googleapis.com", "/youtube/v3/channels", YT_CHANNEL)
    items = {"items": [{"snippet": {"title": f"Video {i}", "description": "d", "publishedAt": "2026-10-01T00:00:00Z"},
                        "contentDetails": {"videoId": f"v{i}", "videoPublishedAt": f"2026-10-{i + 1:02d}T12:00:00Z"}}
                       for i in range(3)]}
    router.add("www.googleapis.com", "/youtube/v3/playlistItems", items)
    router.add("www.googleapis.com", "/youtube/v3/videos",
               {"items": [{"id": f"v{i}", "statistics": {"viewCount": "100", "likeCount": "9", "commentCount": "2"}} for i in range(3)]})
    data = run(youtube_api.fetch("@kanal", router.client(), make_settings(youtube_api_key="k"), 200))
    assert data.profile.followers == 12345 and data.profile.following is None
    assert data.profile.username == "kanal"
    assert len(data.posts) == 3 and data.posts[0].likes == 9 and data.posts[0].views == 100
    assert not data.capabilities.following and not data.capabilities.reposts
    assert router.calls[0].url.params["forHandle"] == "@kanal"


def test_youtube_channel_id_and_not_found(router):
    router.add("www.googleapis.com", "/youtube/v3/channels", {"items": []})
    with pytest.raises(SourceError) as e:
        run(youtube_api.fetch("UC" + "b" * 22, router.client(), make_settings(youtube_api_key="k"), 200))
    assert e.value.kind == "not_found"
    assert router.calls[0].url.params["id"] == "UC" + "b" * 22


def test_youtube_quota(router):
    router.add("www.googleapis.com", "/youtube/v3/channels",
               {"error": {"code": 403, "message": "The request cannot be completed because you have exceeded your quota."}},
               status=403)
    with pytest.raises(SourceError) as e:
        run(youtube_api.fetch("kanal", router.client(), make_settings(youtube_api_key="k"), 200))
    assert e.value.kind == "rate_limited"


def test_youtube_bad_key(router):
    router.add("www.googleapis.com", "/youtube/v3/channels",
               {"error": {"code": 400, "message": "API key not valid. Please pass a valid API key."}}, status=400)
    with pytest.raises(SourceError) as e:
        run(youtube_api.fetch("kanal", router.client(), make_settings(youtube_api_key="k"), 200))
    assert e.value.kind == "auth"


# ------------------------------------------------------------------ Instagram (Business Discovery)
def ig_page(after=None, n=3, offset=0):
    media = {"data": [{"id": str(offset + i), "caption": f"caption {i} #ootd", "timestamp": "2026-11-01T10:00:00+0000",
                       "like_count": 5, "comments_count": 1, "permalink": "https://www.instagram.com/p/x/"}
                      for i in range(n)]}
    if after:
        media["paging"] = {"cursors": {"after": after}}
    return {"business_discovery": {"id": "1", "username": "toko", "name": "Toko", "biography": "bio",
                                   "profile_picture_url": "https://scontent.cdninstagram.com/a.jpg",
                                   "followers_count": 2000, "follows_count": 150, "media_count": 300, "media": media},
            "id": "999"}


def test_instagram_success_paging(router):
    pages = iter([ig_page("CUR", 50), ig_page(None, 10, 50)])
    router.add("graph.facebook.com", "/v25.0/999", handler=lambda r: httpx.Response(200, json=next(pages)))
    data = run(meta_api.fetch_instagram("toko", router.client(), make_settings(ig_access_token="t", ig_user_id="999"), 200))
    assert data.profile.followers == 2000 and data.profile.following == 150
    assert len(data.posts) == 60 and data.posts[0].likes == 5
    assert "media.after(CUR)" in router.calls[1].url.params["fields"]
    assert not data.capabilities.created_at and not data.capabilities.hashtag_signal


def test_instagram_not_business(router):
    router.add("graph.facebook.com", "/v25.0/999", {"error": {
        "message": "Invalid user id", "type": "OAuthException", "code": 110, "error_subcode": 2207013}}, status=400)
    with pytest.raises(SourceError) as e:
        run(meta_api.fetch_instagram("pribadi", router.client(), make_settings(ig_access_token="t", ig_user_id="999"), 200))
    assert e.value.kind == "unsupported"


def test_instagram_expired_token(router):
    router.add("graph.facebook.com", "/v25.0/999", {"error": {
        "message": "Error validating access token: Session has expired", "type": "OAuthException", "code": 190}}, status=400)
    with pytest.raises(SourceError) as e:
        run(meta_api.fetch_instagram("toko", router.client(), make_settings(ig_access_token="t", ig_user_id="999"), 200))
    assert e.value.kind == "auth"


# ------------------------------------------------------------------ Threads
def test_threads_success_with_field_fallback(router):
    def profile(req):
        if "follower_count" in req.url.params.get("fields", ""):
            return httpx.Response(400, json={"error": {"message": "(#100) Tried accessing nonexisting field (follower_count)", "code": 100}})
        return httpx.Response(200, json={"id": "7", "username": "zuck", "name": "Mark", "threads_biography": "bio",
                                         "threads_profile_picture_url": "https://x/y.jpg", "is_verified": True})
    router.add("graph.threads.net", "/v1.0/profile_lookup", handler=profile)
    router.add("graph.threads.net", "/v1.0/profile_posts", {"data": [
        {"id": "1", "text": "halo", "timestamp": "2026-11-01T10:00:00+0000", "media_type": "TEXT_POST"},
        {"id": "2", "timestamp": "2026-11-02T10:00:00+0000", "media_type": "REPOST_FACADE"}]})
    data = run(meta_api.fetch_threads("zuck", router.client(), make_settings(threads_access_token="t"), 200))
    assert data.profile.bio == "bio" and data.profile.verified is True
    assert len(data.posts) == 2 and data.posts[1].is_repost
    assert not data.capabilities.likes


def test_threads_permission_error(router):
    router.add("graph.threads.net", "/v1.0/profile_lookup",
               {"error": {"message": "Application does not have permission for this action", "code": 10}}, status=400)
    with pytest.raises(SourceError) as e:
        run(meta_api.fetch_threads("zuck", router.client(), make_settings(threads_access_token="t"), 200))
    assert e.value.kind == "auth"


# ------------------------------------------------------------------ ScrapeCreators (bentuk respons bervariasi)
TIKTOK_PROFILE = {"user": {"id": "6", "uniqueId": "si.tiktok", "nickname": "Si TikTok", "signature": "bio",
                           "avatarLarger": "https://p16.tiktokcdn.com/a.jpeg", "verified": False, "createTime": 1600000000,
                           "privateAccount": False},
                  "stats": {"followerCount": 1200, "followingCount": 3000, "heartCount": 9000, "videoCount": 40}}
TIKTOK_VIDEOS = {"aweme_list": [{"aweme_id": str(i), "desc": f"video {i} #fyp", "create_time": 1764000000 + i * 3600,
                                 "statistics": {"digg_count": 50, "comment_count": 3, "share_count": 1, "play_count": 900},
                                 "author": {"follower_count": 1, "uid": "x"}} for i in range(20)],
                 "max_cursor": 1763000000000, "has_more": 0}


def test_scrapecreators_tiktok(router):
    router.add("api.scrapecreators.com", "/v1/tiktok/profile", TIKTOK_PROFILE)
    router.add("api.scrapecreators.com", "/v3/tiktok/profile/videos", TIKTOK_VIDEOS)
    data = run(scrapecreators.make_fetch("tiktok")("si.tiktok", router.client(), make_settings(scrapecreators_api_key="k"), 200))
    p = data.profile
    assert (p.followers, p.following, p.username) == (1200, 3000, "si.tiktok")
    assert p.created_at.year == 2020 and p.bio == "bio"
    assert len(data.posts) == 20
    assert (data.posts[0].likes, data.posts[0].replies, data.posts[0].views) == (50, 3, 900)
    assert router.calls[0].headers["x-api-key"] == "k"
    assert len(router.calls) == 2  # has_more=0 -> berhenti


def test_scrapecreators_instagram_web_shape(router):
    profile = {"data": {"user": {"username": "pribadi", "full_name": "Pribadi", "biography": "", "is_private": False,
                                 "profile_pic_url_hd": "https://scontent/x.jpg", "edge_followed_by": {"count": 321},
                                 "edge_follow": {"count": 4000}, "edge_owner_to_timeline_media": {"count": 12}}}}
    posts = {"items": [{"pk": "1", "taken_at": 1764000000, "caption": {"text": "halo #a #b"}, "like_count": 3,
                        "comment_count": 0}], "more_available": False}
    router.add("api.scrapecreators.com", "/v1/instagram/profile", profile)
    router.add("api.scrapecreators.com", "/v2/instagram/user/posts", posts)
    data = run(scrapecreators.make_fetch("instagram")("pribadi", router.client(), make_settings(scrapecreators_api_key="k"), 200))
    assert data.profile.followers == 321 and data.profile.following == 4000
    assert data.posts[0].text == "halo #a #b" and data.posts[0].likes == 3
    assert not data.capabilities.created_at


def test_scrapecreators_x_legacy_shape_popular_only(router):
    profile = {"legacy": {"screen_name": "contoh", "name": "C", "created_at": "Wed Oct 10 20:19:24 +0000 2018",
                          "followers_count": 5, "friends_count": 700, "description": "",
                          "profile_image_url_https": "https://abs.twimg.com/sticky/default_profile_images/x.png"},
               "rest_id": "1"}
    def tweets(req):
        cur = req.url.params.get("cursor")
        base = 0 if not cur else 100
        items = [{"rest_id": str(base + i), "legacy": {"full_text": "RT @x: halo" if i == 0 else f"tweet {i}",
                  "created_at": "Wed Nov 05 10:00:00 +0000 2026", "favorite_count": 1, "retweet_count": 0, "reply_count": 0}}
                 for i in range(10)]
        return httpx.Response(200, json={"tweets": items, **({"cursor": "NEXT"} if not cur else {})})
    router.add("api.scrapecreators.com", "/v1/twitter/profile", profile)
    router.add("api.scrapecreators.com", "/v1/twitter/user-tweets", handler=tweets)
    data = run(scrapecreators.make_fetch("x")("contoh", router.client(), make_settings(scrapecreators_api_key="k"), 200))
    assert data.profile.has_profile_photo is False  # avatar default
    assert data.profile.created_at.year == 2018 and data.profile.following == 700
    # Scraping X hanya memberi tweet terpopuler dalam satu halaman: tidak berpindah halaman,
    # dan fitur frekuensi/jarak antar-posting serta rasio retweet ditandai "tidak tersedia".
    assert len(data.posts) == 10 and any(p.is_repost for p in data.posts)
    assert sum(c.url.path.endswith("user-tweets") for c in router.calls) == 1
    assert not data.capabilities.chronological and not data.capabilities.reposts
    assert any("terpopuler" in n for n in data.notes)


def test_scrapecreators_threads_pagination(router):
    def posts(req):
        cur = req.url.params.get("cursor")
        base = 0 if not cur else 100
        items = [{"pk": str(base + i), "taken_at": 1767600000 - (base + i) * 3600, "caption": {"text": f"post {i}"},
                  "like_count": 1} for i in range(10)]
        return httpx.Response(200, json={"success": True, "posts": items, **({"cursor": "NEXT"} if not cur else {})})
    router.add("api.scrapecreators.com", "/v1/threads/profile", {"success": True, "username": "a", "follower_count": 3})
    router.add("api.scrapecreators.com", "/v1/threads/user/posts", handler=posts)
    data = run(scrapecreators.make_fetch("threads")("a", router.client(), make_settings(scrapecreators_api_key="k"), 200))
    assert len(data.posts) == 20 and data.capabilities.chronological and data.capabilities.reposts
    assert data.posts[0].created_at > data.posts[-1].created_at  # terbaru dulu


def test_scrapecreators_relative_times_disable_timing(router):
    router.add("api.scrapecreators.com", "/v1/youtube/channel", {"channelId": "UCx", "name": "Kanal", "subscriberCount": 900})
    router.add("api.scrapecreators.com", "/v1/youtube/channel-videos", {"videos": [
        {"id": "a", "title": "Video A", "publishedTimeText": "2 weeks ago", "viewCountInt": 10},
        {"id": "b", "title": "Video B", "publishedTimeText": "3 days ago"}]})
    data = run(scrapecreators.make_fetch("youtube")("kanal", router.client(), make_settings(scrapecreators_api_key="k"), 200))
    assert len(data.posts) == 2 and not data.capabilities.precise_time
    assert any("perkiraan" in n for n in data.notes)


def test_scrapecreators_not_found_and_private(router):
    router.add("api.scrapecreators.com", "/v1/tiktok/profile", {"success": False, "message": "User not found"})
    with pytest.raises(SourceError) as e:
        run(scrapecreators.make_fetch("tiktok")("x", router.client(), make_settings(scrapecreators_api_key="k"), 200))
    assert e.value.kind == "not_found"
    r2 = type(router)()
    r2.add("api.scrapecreators.com", "/v1/tiktok/profile", {**TIKTOK_PROFILE, "user": {**TIKTOK_PROFILE["user"], "privateAccount": True}})
    with pytest.raises(SourceError) as e:
        run(scrapecreators.make_fetch("tiktok")("x", r2.client(), make_settings(scrapecreators_api_key="k"), 200))
    assert e.value.kind == "private"


def test_scrapecreators_posts_failure_keeps_profile(router):
    router.add("api.scrapecreators.com", "/v1/tiktok/profile", TIKTOK_PROFILE)
    router.add("api.scrapecreators.com", "/v3/tiktok/profile/videos", {"message": "boom"}, status=500)
    data = run(scrapecreators.make_fetch("tiktok")("si.tiktok", router.client(), make_settings(scrapecreators_api_key="k"), 200))
    assert data.posts == [] and data.notes


def test_scrapecreators_endpoint_override(router, monkeypatch):
    monkeypatch.setenv("SCRAPECREATORS_ENDPOINTS", '{"tiktok": {"posts": "/v9/tiktok/videos"}}')
    router.add("api.scrapecreators.com", "/v1/tiktok/profile", TIKTOK_PROFILE)
    router.add("api.scrapecreators.com", "/v9/tiktok/videos", TIKTOK_VIDEOS)
    data = run(scrapecreators.make_fetch("tiktok")("si.tiktok", router.client(), make_settings(scrapecreators_api_key="k"), 200))
    assert len(data.posts) == 20


# ------------------------------------------------------------------ fallback
def test_fallback_official_unsupported_then_scraping(router):
    router.add("graph.facebook.com", "/v25.0/999", {"error": {"message": "Invalid user id", "code": 110}}, status=400)
    router.add("api.scrapecreators.com", "/v1/instagram/profile",
               {"data": {"user": {"username": "pribadi", "edge_followed_by": {"count": 3}, "edge_follow": {"count": 4}}}})
    router.add("api.scrapecreators.com", "/v2/instagram/user/posts", {"items": []})
    s = make_settings(ig_access_token="t", ig_user_id="999", scrapecreators_api_key="k")
    data, attempts = run(sources.fetch_account("instagram", "pribadi", s, router.client()))
    assert data.source_id == "scrapecreators_instagram"
    assert [a["status"] for a in attempts] == ["error", "ok"]


def test_fallback_stops_on_definitive_not_found(router):
    router.add("api.x.com", "/2/users/by/username/hilang", {"errors": [{"title": "Not Found Error", "detail": "Could not find user"}]})
    s = make_settings(x_bearer_token="t", scrapecreators_api_key="k")
    with pytest.raises(SourceError) as e:
        run(sources.fetch_account("x", "hilang", s, router.client()))
    assert e.value.kind == "not_found"
    assert not any(c.url.host == "api.scrapecreators.com" for c in router.calls)


def test_fallback_skips_unconfigured(router):
    router.add("api.scrapecreators.com", "/v1/twitter/profile", {"legacy": {"screen_name": "a", "followers_count": 1}})
    router.add("api.scrapecreators.com", "/v1/twitter/user-tweets", {"tweets": []})
    data, attempts = run(sources.fetch_account("x", "a", make_settings(scrapecreators_api_key="k"), router.client()))
    assert attempts[0]["status"] == "skipped" and data.source_id == "scrapecreators_x"


def test_no_source_configured():
    with pytest.raises(SourceError) as e:
        run(sources.fetch_account("tiktok", "a", make_settings(), httpx.AsyncClient()))
    assert e.value.kind == "not_configured"


def test_network_timeout(router):
    def boom(req):
        raise httpx.ConnectTimeout("timeout")
    router.add("api.x.com", "/2/users/by/username/a", handler=boom)
    with pytest.raises(SourceError) as e:
        run(x_api.fetch("a", router.client(), make_settings(x_bearer_token="t"), 200))
    assert e.value.kind == "upstream"
