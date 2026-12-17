"""Uji penganalisis, parser input, dan endpoint web."""

import asyncio
import json
import math

import pytest
from fastapi.testclient import TestClient

from buzzer_detector.analyzer import analyze
from buzzer_detector.inputs import parse_account_input
from buzzer_detector.sources import demo
from buzzer_detector.sources.base import Capabilities


@pytest.mark.parametrize("text,expected", [
    ("@jokowi", (None, "jokowi")),
    ("https://www.instagram.com/najwashihab/", ("instagram", "najwashihab")),
    ("tiktok.com/@ferry.irwandi?lang=id", ("tiktok", "ferry.irwandi")),
    ("https://twitter.com/elonmusk/status/1", ("x", "elonmusk")),
    ("https://www.youtube.com/@NarasiNewsroom/videos", ("youtube", "NarasiNewsroom")),
    ("https://www.threads.net/@zuck", ("threads", "zuck")),
])
def test_parse_account_input(text, expected):
    assert parse_account_input(text) == expected


@pytest.mark.parametrize("bad", ["", "nama dengan spasi", "https://www.instagram.com/p/ABC/", "<script>"])
def test_parse_account_input_invalid(bad):
    with pytest.raises(ValueError):
        parse_account_input(bad)


@pytest.mark.parametrize("name,buzzer", [("kampanye_serentak", True), ("kampanye_campuran", True),
                                         ("pengguna_biasa", False), ("aktivis_vokal", False)])
def test_demo_accounts_classified(bundle, name, buzzer):
    r = analyze(asyncio.run(demo.fetch(name)), bundle)
    p = r["score"]["probability"]
    assert (p >= r["score"]["threshold"]) == buzzer
    json.dumps(r)  # hasil harus bisa dijadikan JSON


def test_missing_capabilities_become_unknown(bundle):
    data = asyncio.run(demo.fetch("pengguna_biasa"))
    data.capabilities = Capabilities(created_at=False, following=False, reposts=False, hashtag_signal=False)
    data.profile.created_at = None
    data.profile.following = None
    r = analyze(data, bundle)
    na = {i["key"] for i in r["indicators"] if i["status"] == "na"}
    assert {"account_age_days", "follow_ratio", "repost_ratio", "hashtags_per_post"} <= na
    assert 0 <= r["score"]["probability"] <= 1 and not math.isnan(r["score"]["probability"])


def test_no_posts(bundle):
    data = asyncio.run(demo.fetch("pengguna_biasa"))
    data.posts = []
    r = analyze(data, bundle)
    assert r["habits"]["n_posts"] == 0 and r["confidence"]["level"] == "rendah"


@pytest.fixture(scope="module")
def client():
    from web.app import app

    with TestClient(app) as c:
        yield c


def test_index_and_platforms(client):
    assert client.get("/").status_code == 200
    d = client.get("/api/platforms").json()
    assert {p["id"] for p in d["platforms"]} >= {"instagram", "tiktok", "x", "youtube", "threads", "demo"}


def test_analyze_demo_and_cache(client):
    r = client.get("/api/analyze", params={"platform": "demo", "username": "kampanye_serentak"})
    assert r.status_code == 200
    # Web tidak boleh memvonis: tidak ada skor, status, atau kata "buzzer" di respons.
    d = r.json()
    assert not {"score", "confidence", "reasons", "model"} & set(d)
    assert all(set(i) == {"key", "label", "value"} for i in d["indicators"])
    assert "buzzer" not in r.text.lower()
    r2 = client.get("/api/analyze", params={"platform": "demo", "username": "kampanye_serentak"})
    assert r2.json()["cached"] is True


@pytest.mark.parametrize("params,status", [
    ({"platform": "demo", "username": "tidak_ada"}, 404),
    ({"platform": "auto", "username": "tanpa_platform"}, 400),
    ({"platform": "demo", "username": "a b"}, 400),
    ({"platform": "mars", "username": "a"}, 400),
    ({"platform": "demo", "username": "pengguna_biasa", "tz": "Bulan/Sabit"}, 400),
])
def test_analyze_errors(client, params, status):
    r = client.get("/api/analyze", params=params)
    assert r.status_code == status and r.json()["error"]["message"]


def test_analyze_not_configured_platform(client, monkeypatch):
    from web.app import state
    for k in ("scrapecreators_api_key", "ig_access_token", "ig_user_id"):
        monkeypatch.setattr(state.settings, k, "")
    r = client.get("/api/analyze", params={"platform": "auto", "username": "https://www.tiktok.com/@abc"})
    assert r.status_code == 503 and r.json()["error"]["kind"] == "not_configured"


CSV = "created_at,text,is_repost,likes,replies\n" + "\n".join(
    f"2026-11-{d:02d} {h:02d}:{m:02d},teks ke {d}{h} tentang kopi dan kerja,false,{d},1"
    for d in range(1, 21) for h, m in ((8, 5), (19, 30)))


def test_upload_csv(client):
    r = client.post("/api/analyze-upload", data={"platform": "x", "username": "akunku", "followers": "120",
                                                 "following": "300", "created_at": "2020-01-01"},
                    files={"file": ("posts.csv", CSV, "text/csv")})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["habits"]["n_posts"] == 40 and d["profile"]["followers"] == 120
    assert d["habits"]["hours"][8] == 20  # waktu lokal dipertahankan


def test_upload_raw_json(client):
    raw = {"aweme_list": [{"aweme_id": str(i), "desc": "video", "create_time": 1764000000 + i * 5000} for i in range(15)]}
    r = client.post("/api/analyze-upload", data={"platform": "tiktok", "username": "a"},
                    files={"file": ("raw.json", json.dumps(raw), "application/json")})
    assert r.status_code == 200 and r.json()["habits"]["n_posts"] == 15


def test_upload_invalid(client):
    r = client.post("/api/analyze-upload", data={"platform": "x"}, files={"file": ("a.csv", "kolom\n1", "text/csv")})
    assert r.status_code == 400
