"""Parser diuji terhadap contoh respons resmi ScrapeCreators (lihat tests/fixtures/scrapecreators/README.md),
pemetaan kesalahannya, dan ketahanan terhadap JSON yang rusak/berubah bentuk."""

import asyncio
import copy
import json
import random
from pathlib import Path

import httpx
import pytest

from conftest import make_settings
from buzzer_detector.sources import base, scrapecreators as sc

FIX = Path(__file__).parent / "fixtures" / "scrapecreators"
SAMPLES = {
    "tiktok": ("v1_tiktok_profile.json", "v3_tiktok_profile_videos.json", "/v1/tiktok/profile", "/v3/tiktok/profile/videos"),
    "instagram": ("v1_instagram_profile.json", "v2_instagram_user_posts.json", "/v1/instagram/profile", "/v2/instagram/user/posts"),
    "x": ("v1_twitter_profile.json", "v1_twitter_user-tweets.json", "/v1/twitter/profile", "/v1/twitter/user-tweets"),
    "threads": ("v1_threads_profile.json", "v1_threads_user_posts.json", "/v1/threads/profile", "/v1/threads/user/posts"),
    "youtube": ("v1_youtube_channel.json", "v1_youtube_channel-videos.json", "/v1/youtube/channel", "/v1/youtube/channel-videos"),
}
HOST = "api.scrapecreators.com"


def sample(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))["sample"]


def run(coro):
    return asyncio.run(coro)


def fetch(platform, router, username="akun"):
    return run(sc.make_fetch(platform)(username, router.client(), make_settings(scrapecreators_api_key="k"), 200))


# ------------------------------------------------------------------ bentuk respons resmi

EXPECTED_PROFILE = {
    "tiktok": dict(username="stoolpresidente", followers=4100000, following=74, created_year=2019, photo=True),
    "instagram": dict(username="adrianhorning", followers=25116, following=101, created_year=None, photo=True),
    "x": dict(username="Austen", followers=377608, following=1051, created_year=2010, photo=True, user_id="221838349"),
    "threads": dict(username="sportsillustrated", followers=551296, following=None, created_year=None, photo=True),
    "youtube": dict(username="ThePatMcAfeeShow", followers=2750000, following=None, created_year=2017, photo=True,
                    post_count=9221),
}


@pytest.mark.parametrize("platform", list(SAMPLES))
def test_official_profile_samples(platform):
    exp = EXPECTED_PROFILE[platform]
    p = sc.parse_profile(sample(SAMPLES[platform][0]), platform, "input_pengguna")
    assert p.username == exp["username"]
    assert p.followers == exp["followers"] and p.following == exp["following"]
    assert (p.created_at.year if p.created_at else None) == exp["created_year"]
    assert p.has_profile_photo is exp["photo"] and p.avatar_url.startswith("https://")
    if "user_id" in exp:
        assert p.user_id == exp["user_id"]
    if "post_count" in exp:
        assert p.post_count == exp["post_count"]


def test_official_post_samples():
    tt, ok = sc.parse_posts(sample(SAMPLES["tiktok"][1]))
    assert ok and tt[0].likes == 18651 and tt[0].views == 141567 and tt[0].created_at.year == 2025

    ig, ok = sc.parse_posts(sample(SAMPLES["instagram"][1]))
    assert ok and ig[0].likes == 387 and ig[0].replies == 12 and ig[0].text.startswith("Dana")

    x, ok = sc.parse_posts(sample(SAMPLES["x"][1]))
    # Tanggal tweet (legacy.created_at), bukan tanggal pembuatan akun penulis di core.user_results.
    assert ok and x[0].created_at.year == 2024 and x[0].likes == 1722 and x[0].reposts == 64
    assert x[0].views == 493762 and not x[0].is_repost

    th, ok = sc.parse_posts(sample(SAMPLES["threads"][1]))
    assert ok and th[0].replies == 159 and th[0].likes == 6545
    assert th[0].pinned  # pinned_post_info.is_pinned_to_profile = true

    yt, ok = sc.parse_posts(sample(SAMPLES["youtube"][1]))
    # publishedTime (ISO) dipakai, tapi tidak presisi karena dihitung dari publishedTimeText ("9 days ago").
    assert not ok and yt[0].created_at.isoformat().startswith("2025-01-23T22:48") and yt[0].views == 110447


@pytest.mark.parametrize("platform", list(SAMPLES))
def test_official_samples_full_fetch(router, platform):
    prof, posts, p_path, v_path = SAMPLES[platform]
    router.add(HOST, p_path, sample(prof))
    page = sample(posts)
    # Halaman kedua kosong supaya paginasi berhenti.
    router.add(HOST, v_path, handler=lambda req: httpx.Response(
        200, json=page if len([c for c in router.calls if c.url.path == v_path]) == 1 else {"items": []}))
    data = fetch(platform, router)
    assert data.profile.followers == EXPECTED_PROFILE[platform]["followers"]
    assert len(data.posts) >= 1 and not data.official
    json.dumps(data.profile_dict())


def test_extra_params_sent(router):
    router.add(HOST, "/v1/tiktok/profile", sample(SAMPLES["tiktok"][0]))
    router.add(HOST, "/v3/tiktok/profile/videos", {"aweme_list": []})
    fetch("tiktok", router)
    assert router.calls[1].url.params["sort_by"] == "latest"
    assert router.calls[0].headers["x-api-key"] == "k"


def test_youtube_channel_id_input(router):
    cid = "UC" + "x" * 22
    router.add(HOST, "/v1/youtube/channel", sample(SAMPLES["youtube"][0]))
    router.add(HOST, "/v1/youtube/channel-videos", {"videos": []})
    fetch("youtube", router, cid)
    assert router.calls[0].url.params["channelId"] == cid and "handle" not in router.calls[0].url.params
    assert router.calls[1].url.params["sort"] == "latest"


# ------------------------------------------------------------------ posting disematkan

def _tiktok_posts(n, pinned_idx=()):
    return {"aweme_list": [{"aweme_id": str(i), "desc": f"v{i}", "create_time": 1767600000 - i * 86400,
                            "is_top": 1 if i in pinned_idx else 0} for i in range(n)]}


def test_pinned_posts_dropped(router):
    router.add(HOST, "/v1/tiktok/profile", {"user": {"uniqueId": "a", "followerCount": 5}})
    router.add(HOST, "/v3/tiktok/profile/videos", _tiktok_posts(6, pinned_idx={0, 1}))
    data = fetch("tiktok", router)
    assert [p.id for p in data.posts] == ["2", "3", "4", "5"]
    assert any("disematkan" in n for n in data.notes)


def test_pinned_kept_when_too_few_posts(router):
    router.add(HOST, "/v1/tiktok/profile", {"user": {"uniqueId": "a", "followerCount": 5}})
    router.add(HOST, "/v3/tiktok/profile/videos", _tiktok_posts(3, pinned_idx={0, 1}))
    assert len(fetch("tiktok", router).posts) == 3


# ------------------------------------------------------------------ pemetaan kesalahan

@pytest.mark.parametrize("status,body,kind", [
    (404, {"success": False, "error": "not_found", "message": "Profile is private"}, "private"),
    (403, {"success": False, "error": "forbidden", "message": "Profile is age restricted"}, "unsupported"),
    (404, {"success": False, "error": "not_found", "message": "Profile is restricted"}, "unsupported"),
    (404, {"success": False, "error": "not_found", "message": "Account doesn't exist"}, "not_found"),
    (200, {"success": True, "errorStatus": 404, "message": "Account doesn't exist"}, "not_found"),
    (401, {"success": False, "message": "Invalid API key"}, "auth"),
    (402, {"success": False, "message": "You are out of credits"}, "rate_limited"),
    (503, {"message": "Service Unavailable"}, "upstream"),  # gangguan server, bukan status akun
])
def test_error_mapping(router, status, body, kind):
    router.add(HOST, "/v1/instagram/profile", body, status=status)
    with pytest.raises(base.SourceError) as e:
        fetch("instagram", router)
    assert e.value.kind == kind


def test_server_error_is_retried(router):
    router.add(HOST, "/v1/instagram/profile", {"message": "Service Unavailable"}, status=503)
    with pytest.raises(base.SourceError):
        fetch("instagram", router)
    assert len(router.calls) == 1 + base.MAX_RETRIES


def test_posts_not_found_means_no_posts(router):
    router.add(HOST, "/v1/instagram/profile", sample(SAMPLES["instagram"][0]))
    router.add(HOST, "/v2/instagram/user/posts", {"success": True, "message": "Posts not found"}, status=404)
    data = fetch("instagram", router)
    assert data.posts == [] and data.profile.username == "adrianhorning"
    assert any("tidak punya posting" in n for n in data.notes)


def test_second_page_failure_keeps_first_page(router):
    def videos(req):
        if req.url.params.get("max_cursor"):
            return httpx.Response(500, json={"message": "boom"})
        return httpx.Response(200, json={**_tiktok_posts(5), "max_cursor": 99, "has_more": 1})
    router.add(HOST, "/v1/tiktok/profile", {"user": {"uniqueId": "a"}})
    router.add(HOST, "/v3/tiktok/profile/videos", handler=videos)
    data = fetch("tiktok", router)
    assert len(data.posts) == 5 and any("berikutnya gagal" in n for n in data.notes)


# ------------------------------------------------------------------ JSON rusak / berubah bentuk

JUNK = [None, "", "abc", -1, 0, 1e30, float("nan"), True, [], {}, [None], {"x": None}, "9 days ago", "2.5M"]


def _mutate(obj, rng, rate=0.15):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            r = rng.random()
            if r < rate / 2:
                continue  # kunci hilang
            out[k] = rng.choice(JUNK) if r < rate else _mutate(v, rng, rate)
        return out
    if isinstance(obj, list):
        return [_mutate(v, rng, rate) for v in obj if rng.random() > rate / 3]
    return obj


@pytest.mark.parametrize("name", sorted(p.name for p in FIX.glob("*.json")))
def test_parsers_never_crash_on_garbled_json(name):
    rng = random.Random(name)
    original = sample(name)
    for _ in range(150):
        garbled = _mutate(copy.deepcopy(original), rng)
        p = sc.parse_profile(garbled, "x", "cadangan")
        assert isinstance(p.username, str) and p.username
        posts, _ = sc.parse_posts(garbled)
        for post in posts:
            assert post.created_at.tzinfo is not None
            for v in (post.likes, post.replies, post.reposts, post.views):
                assert v is None or (isinstance(v, int) and v >= 0)
        sc.next_cursor(garbled)
        sc.drop_pinned(posts)


@pytest.mark.parametrize("payload", [None, [], "teks", 123, {"data": None}, {"items": "bukan daftar"}])
def test_check_payload_odd_shapes(payload):
    if not isinstance(payload, dict):
        with pytest.raises(base.SourceError):
            sc._check_payload(payload, "a", "x")
    else:
        sc._check_payload(payload, "a", "x")
        sc.parse_profile(payload, "x", "a")
        sc.parse_posts(payload)


# ------------------------------------------------------------------ coba ulang get_json

def test_get_json_retries_then_succeeds(router):
    n = {"i": 0}

    def flaky(req):
        n["i"] += 1
        if n["i"] == 1:
            raise httpx.ConnectTimeout("lambat")
        if n["i"] == 2:
            return httpx.Response(502, json={"message": "bad gateway"})
        return httpx.Response(200, json={"ok": True})
    router.add("api.contoh.com", "/a", handler=flaky)
    assert run(base.get_json(router.client(), "https://api.contoh.com/a")) == {"ok": True}
    assert n["i"] == 3


def test_get_json_429_honours_short_retry_after(router):
    n = {"i": 0}

    def limited(req):
        n["i"] += 1
        if n["i"] == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, json={"message": "slow down"})
        return httpx.Response(200, json={"ok": True})
    router.add("api.contoh.com", "/a", handler=limited)
    assert run(base.get_json(router.client(), "https://api.contoh.com/a")) == {"ok": True}


def test_get_json_429_long_retry_after_fails_fast(router):
    router.add("api.contoh.com", "/a", handler=lambda r: httpx.Response(429, headers={"Retry-After": "3600"}, json={}))
    with pytest.raises(base.SourceError) as e:
        run(base.get_json(router.client(), "https://api.contoh.com/a"))
    assert e.value.kind == "rate_limited" and len(router.calls) == 1


def test_network_error_message_hides_tokens(router):
    def boom(req):
        raise httpx.ConnectError(f"gagal ke {req.url}")
    router.add("graph.facebook.com", "/v1/me", handler=boom)
    with pytest.raises(base.SourceError) as e:
        run(base.get_json(router.client(), "https://graph.facebook.com/v1/me", params={"access_token": "RAHASIA123"}))
    assert "RAHASIA123" not in (e.value.detail or "")


@pytest.mark.parametrize("text,value", [("9,221 videos", 9221), ("2.75M subscribers", 2750000), ("1.2K", 1200),
                                        ("110,447 views", 110447), ("2024-01-01", None), ("abc", None)])
def test_count_text(text, value):
    assert base.to_int(text) == value
