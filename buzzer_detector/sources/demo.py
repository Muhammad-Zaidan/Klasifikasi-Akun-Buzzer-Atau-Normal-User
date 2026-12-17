"""Akun contoh (sintetis) agar web bisa dicoba tanpa API key."""

from __future__ import annotations

import random
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .base import AccountData, Capabilities, Post, Profile, SourceError

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import generate_synthetic as gs  # noqa: E402

DEMO_ACCOUNTS = {
    "kampanye_serentak": "Pola kampanye: akun baru, posting template yang sama secara serentak",
    "kampanye_campuran": "Pola campuran: akun lama, posting kampanye diselingi banyak posting lain",
    "pengguna_biasa": "Pengguna biasa dengan topik beragam",
    "aktivis_vokal": "Pengguna asli yang sangat aktif soal politik",
}

TZ = "Asia/Jakarta"


def _make(name: str, seed: int):
    rng, np_rng = random.Random(seed), np.random.default_rng(seed)
    if name == "kampanye_serentak":
        return gs.gen_buzzers(1, rng, np_rng, 0, stealth_team_p=0.0, stealth_p=0.0)
    if name == "kampanye_campuran":
        return gs.gen_buzzers(1, rng, np_rng, 0, stealth_team_p=1.0)
    if name == "pengguna_biasa":
        return gs.gen_real_users(1, rng, np_rng, 0, activist_p=0.0)
    return gs.gen_real_users(1, rng, np_rng, 0, activist_p=1.0)


def _representative(name: str, acc: dict, posts: list) -> bool:
    """Pilih contoh yang mewakili tipenya (deterministik)."""
    n = len(posts)
    age = (gs.REF_DATE - acc["created_at"]).days
    if name == "kampanye_serentak":
        return age < 150 and n >= 40 and acc["username"][-1].isdigit()
    if name == "kampanye_campuran":
        return age > 300 and n >= 60 and acc["has_profile_photo"]
    if name == "pengguna_biasa":
        return 30 <= n <= 150
    return n >= 100


def _generate(name: str):
    base = sum(map(ord, name))
    for seed in range(base, base + 500):
        accounts, posts = _make(name, seed)
        if _representative(name, accounts[0], posts):
            return accounts[0], posts
    return accounts[0], posts


def _to_utc(ts: pd.Timestamp, shift: pd.Timedelta) -> datetime:
    return (ts + shift).floor("s").tz_localize(TZ).tz_convert("UTC").to_pydatetime()


async def fetch(username: str, client=None, settings=None, max_posts: int = 200) -> AccountData:
    name = username.lower()
    if name not in DEMO_ACCOUNTS:
        raise SourceError("Akun demo tidak dikenal. Pilih salah satu: " + ", ".join(DEMO_ACCOUNTS), "not_found")
    acc, raw_posts = _generate(name)
    # Geser waktu agar data terlihat baru (posting terakhir = sekarang).
    now_local = pd.Timestamp(datetime.now(timezone.utc)).tz_convert(TZ).tz_localize(None).floor("min")
    shift = now_local - gs.REF_DATE
    raw_posts = sorted(raw_posts, key=lambda p: p["created_at"], reverse=True)[:max_posts]
    posts = [Post(id=p["post_id"], created_at=_to_utc(p["created_at"], shift), text=p["text"],
                  is_repost=bool(p["is_repost"]), likes=p["likes"], replies=p["replies"], reposts=p["reposts"])
             for p in raw_posts]
    profile = Profile(
        platform="demo", username=name, display_name=acc["username"], user_id=name,
        created_at=_to_utc(acc["created_at"], shift), followers=int(acc["followers_count"]),
        following=int(acc["following_count"]), post_count=len(raw_posts), bio=acc["bio"],
        has_profile_photo=bool(acc["has_profile_photo"]), verified=False,
    )
    return AccountData(profile=profile, posts=posts, source_id="demo", source_label="Data contoh (sintetis)",
                       official=True, capabilities=Capabilities(),
                       notes=["Ini akun contoh buatan, bukan akun sungguhan. " + DEMO_ACCOUNTS[name] + "."])
