"""Ketahanan server: fallback antar-sumber, batas waktu, cache berbatas, header keamanan, kesalahan tak terduga."""

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import make_settings
from buzzer_detector import sources
from buzzer_detector.sources import SourceDef, youtube_api
from buzzer_detector.sources.base import SourceError


def run(coro):
    return asyncio.run(coro)


def test_unexpected_exception_falls_back_to_next_source(monkeypatch):
    async def broken(*a, **k):
        raise KeyError("bentuk respons berubah")

    async def good(username, client, settings, max_posts):
        return await sources.demo.fetch("pengguna_biasa")

    monkeypatch.setitem(sources.PLATFORMS, "uji", {"label": "Uji", "sources": [
        SourceDef("a", "Sumber A", True, broken, lambda s: True),
        SourceDef("b", "Sumber B", False, good, lambda s: True)]})
    data, attempts = run(sources.fetch_account("uji", "x", make_settings(), httpx.AsyncClient()))
    assert [a["status"] for a in attempts] == ["error", "ok"]
    assert attempts[0]["kind"] == "upstream" and data.posts


def test_youtube_key_sent_in_header_not_url(router):
    router.add("www.googleapis.com", "/youtube/v3/channels", {"items": []})
    with pytest.raises(SourceError):
        run(youtube_api.fetch("kanal", router.client(), make_settings(youtube_api_key="KUNCI"), 50))
    req = router.calls[0]
    assert req.headers["x-goog-api-key"] == "KUNCI" and "KUNCI" not in str(req.url)


# ------------------------------------------------------------------ komponen web

def test_ttl_cache_eviction_and_expiry(monkeypatch):
    from web import app as webapp

    c = webapp.TTLCache(maxsize=3, ttl=10)
    for i in range(5):
        c.set(i, i)
    assert len(c) == 3 and c.get(0) is None and c.get(4) == 4
    c.get(2)  # 2 baru dipakai -> 3 yang terbuang berikutnya
    c.set(5, 5)
    assert c.get(3) is None and c.get(2) == 2
    now = webapp.time.monotonic()
    monkeypatch.setattr(webapp.time, "monotonic", lambda: now + 11)
    assert c.get(2) is None and len(c) == 2


def test_key_locks_are_released():
    from web.app import KeyLocks

    locks = KeyLocks()

    async def go():
        async def one():
            async with locks.hold("k"):
                await asyncio.sleep(0.01)
        await asyncio.gather(one(), one(), one())
    run(go())
    assert locks.locks == {}


@pytest.fixture(scope="module")
def client():
    from web.app import app

    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def test_security_headers(client):
    r = client.get("/")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert client.get("/api/health").headers["cache-control"] == "no-store"


def test_validation_error_is_json(client):
    r = client.get("/api/analyze")  # username wajib
    assert r.status_code == 400 and r.json()["error"]["kind"] == "invalid"


def test_analysis_timeout(client, monkeypatch):
    from web import app as webapp

    async def slow(*a, **k):
        await asyncio.sleep(5)

    monkeypatch.setattr(webapp, "ANALYZE_TIMEOUT", 0.05)
    monkeypatch.setattr(webapp.sources, "fetch_account", slow)
    r = client.get("/api/analyze", params={"platform": "demo", "username": "lambat_sekali", "refresh": "1"})
    assert r.status_code == 502 and "terlalu lama" in r.json()["error"]["message"]


def test_analysis_crash_returns_json(client, monkeypatch):
    from web import app as webapp

    def crash(*a, **k):
        raise ZeroDivisionError

    monkeypatch.setattr(webapp, "describe", crash)
    r = client.get("/api/analyze", params={"platform": "demo", "username": "pengguna_biasa", "refresh": "1"})
    assert r.status_code == 500 and r.json()["error"]["kind"] == "internal"
    assert r.json()["attempts"][0]["status"] == "ok"  # sumber data tetap dilaporkan


def test_unhandled_exception_returns_json(client, monkeypatch):
    from web import app as webapp

    def boom(settings):
        raise RuntimeError("tak terduga")

    monkeypatch.setattr(webapp.sources, "platform_status", boom)
    r = client.get("/api/platforms")
    assert r.status_code == 500 and r.json()["error"]["kind"] == "internal"


def test_corrupt_model_file(tmp_path):
    from buzzer_detector.modeling import load_bundle

    bad = tmp_path / "model.joblib"
    bad.write_bytes(b"bukan model")
    with pytest.raises(RuntimeError):
        load_bundle(bad, auto_train=False)


@pytest.mark.parametrize("kind,schema,version,retrained", [
    ("synthetic", 1, "same", True),       # format lama -> latih ulang
    ("synthetic", 99, "lain", True),      # scikit-learn beda versi -> latih ulang
    ("synthetic", 99, "same", False),
    ("labeled", 1, "lain", False),        # model berlabel milik pengguna tidak pernah ditimpa
])
def test_outdated_model_handling(tmp_path, monkeypatch, kind, schema, version, retrained):
    import joblib
    import sklearn
    from buzzer_detector import modeling

    path = tmp_path / "m.joblib"
    joblib.dump({"solo": {"schema": schema}, "data_kind": kind,
                 "sklearn_version": sklearn.__version__ if version == "same" else "0.0"}, path)
    monkeypatch.setattr(modeling, "bootstrap_model", lambda p: {"baru": True})
    out = modeling.load_bundle(path)
    assert out.get("baru", False) is retrained


def test_threshold_guard():
    import numpy as np
    from buzzer_detector.modeling import MAX_FALSE_POSITIVE_RATE, THRESHOLD_RANGE, choose_threshold

    rng = np.random.default_rng(0)
    # Pengguna asli hampir semua ~0, buzzer tersebar: F1 terbaik ada di ambang yang sangat rendah.
    y = np.r_[np.zeros(900), np.ones(100)]
    p = np.r_[rng.uniform(0, 0.02, 900), rng.uniform(0.005, 1, 100)]
    assert choose_threshold(y, p) == THRESHOLD_RANGE[0]
    # Skor pengguna asli tinggi: ambang dinaikkan sampai paling banyak 10% dari mereka tertandai.
    p2 = np.r_[rng.uniform(0, 0.6, 900), rng.uniform(0.3, 1, 100)]
    t = choose_threshold(y, p2)
    assert np.mean(p2[:900] >= t) <= MAX_FALSE_POSITIVE_RATE + 0.01 and t <= THRESHOLD_RANGE[1]
