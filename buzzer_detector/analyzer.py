"""Analisis satu akun: skor model, indikator kebiasaan, statistik untuk grafik."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from .features import HASHTAG_RE, MISSING_GROUPS, SOLO_FEATURES, build_features, normalize_text
from .sources.base import AccountData

PROFILE_FEATURES = ["account_age_days", "log_followers", "log_following", "follow_ratio", "username_len",
                    "username_digit_ratio", "username_trailing_digits", "bio_len", "has_profile_photo"]
BEHAVIOUR_FEATURES = [f for f in SOLO_FEATURES if f not in PROFILE_FEATURES]
TIMING_FEATURES = ["interval_cv", "median_interval_min", "burst_ratio"]

VIDEO_PLATFORMS = {"youtube", "tiktok", "instagram"}
# Fitur yang mencurigakan di kedua arah (terlalu teratur ATAU bergerombol; terlalu jarang ATAU sering).
TWO_SIDED = {"interval_cv"}
# Arah yang ditetapkan manual: posting sangat sering patut dicek, posting jarang tidak.
FORCED_DIRECTION = {"posts_per_day": 1}


def _pct(v):
    return f"{v * 100:.0f}%"


def _dur_days(d):
    if d < 60:
        return f"{d:.0f} hari"
    if d < 730:
        return f"{d / 30.4:.0f} bulan"
    return f"{d / 365:.1f} tahun".replace(".", ",")


def _minutes(m):
    if m < 1:
        return "< 1 menit"
    if m < 90:
        return f"{m:.0f} menit"
    if m < 60 * 36:
        return f"{m / 60:.1f} jam".replace(".", ",")
    return f"{m / 1440:.1f} hari".replace(".", ",")


def _num(v, d=1):
    return f"{v:.{d}f}".replace(".", ",")


# fitur -> (label, format nilai, penjelasan bila mencurigakan)
INDICATORS: dict[str, tuple] = {
    "account_age_days": ("Umur akun", _dur_days, "Akun buzzer sering baru dibuat menjelang kampanye."),
    "follow_ratio": ("Rasio follower : following", None,
                     "Mengikuti jauh lebih banyak akun daripada pengikutnya (pola follow-massal)."),
    "log_followers": ("Jumlah follower", lambda v: f"{math.expm1(v):,.0f}".replace(",", "."),
                      "Follower sangat sedikit untuk akun yang aktif menggiring isu."),
    "username_trailing_digits": ("Angka di akhir username", lambda v: f"{v:.0f} digit",
                                 "Username berakhiran deret angka acak khas akun yang dibuat massal."),
    "bio_len": ("Panjang bio", lambda v: f"{v:.0f} karakter", "Bio kosong atau sangat pendek."),
    "has_profile_photo": ("Foto profil", lambda v: "ada" if v >= 0.5 else "tidak ada", "Tidak memakai foto profil."),
    "posts_per_day": ("Frekuensi posting", lambda v: f"{_num(v)} / hari", "Frekuensi posting di luar kebiasaan."),
    "repost_ratio": ("Porsi repost", _pct, "Mayoritas aktivitas hanya menyebarkan ulang konten orang lain."),
    "hashtags_per_post": ("Hashtag per posting", lambda v: _num(v), "Hampir setiap posting membawa hashtag kampanye."),
    "top_hashtag_share": ("Dominasi satu hashtag", _pct, "Terpaku pada satu atau dua hashtag tertentu."),
    "lexical_diversity": ("Keberagaman kosakata", _pct, "Kosakata sangat seragam, seperti mengikuti template."),
    "self_duplicate_ratio": ("Teks berulang", _pct, "Sering memposting teks yang sama berkali-kali."),
    "interval_cv": ("Pola jeda posting", lambda v: f"variasi {_num(v, 2)}",
                    "Jeda posting tidak wajar: terlalu teratur atau bergerombol pada jam tertentu."),
    "median_interval_min": ("Jeda tipikal antar posting", lambda v: _minutes(math.expm1(v)),
                            "Jeda antar posting tidak seperti pengguna biasa."),
    "burst_ratio": ("Posting beruntun (< 2 menit)", _pct, "Banyak posting dikirim beruntun dalam hitungan detik/menit."),
    "hour_entropy": ("Rentang jam aktif", lambda v: f"± {2 ** v:.0f} jam berbeda",
                     "Hanya aktif pada jam-jam tertentu (seperti jadwal 'jam tayang')."),
    "night_ratio": ("Aktif dini hari (00–05)", _pct, "Aktivitas dini hari tidak biasa."),
    "engagement_per_follower": ("Like dibanding follower", lambda v: f"{math.exp(v):.2f}× follower".replace(".", ","),
                                "Like tidak sebanding dengan jumlah follower (indikasi saling-like dalam jaringan)."),
    "reply_received_ratio": ("Balasan dibanding like", lambda v: _num(v, 2),
                             "Banyak like tapi hampir tidak ada percakapan sungguhan."),
}


def _to_frames(data: AccountData, tz: str, now_local: pd.Timestamp):
    p = data.profile
    created_local = (pd.Timestamp(p.created_at).tz_convert(tz).tz_localize(None)
                     if p.created_at else now_local)
    accounts = pd.DataFrame([{
        "account_id": "acc", "username": p.username or "x", "created_at": created_local,
        "followers_count": p.followers or 0, "following_count": p.following or 0, "bio": p.bio or "",
        "has_profile_photo": True if p.has_profile_photo is None else p.has_profile_photo,
    }])
    rows = [{
        "account_id": "acc", "post_id": f"{i}_{post.id}",
        "created_at": pd.Timestamp(post.created_at).tz_convert(tz).tz_localize(None),
        "text": post.text or "", "is_repost": bool(post.is_repost), "likes": post.likes or 0,
        "replies": post.replies or 0, "reposts": post.reposts or 0,
    } for i, post in enumerate(data.posts)]
    posts = pd.DataFrame(rows, columns=["account_id", "post_id", "created_at", "text", "is_repost", "likes",
                                        "replies", "reposts"])
    return accounts, posts


def compute_features(data: AccountData, tz: str, now_local: pd.Timestamp) -> pd.Series:
    accounts, posts = _to_frames(data, tz, now_local)
    feat = build_features(accounts, posts, reference_date=now_local).iloc[0][SOLO_FEATURES].astype(float)
    caps = asdict(data.capabilities)
    for cap, cols in MISSING_GROUPS.items():
        if not caps.get(cap, True):
            feat[cols] = np.nan
    p = data.profile
    if p.followers is None:
        feat[MISSING_GROUPS["followers"]] = np.nan
    if p.following is None:
        feat[MISSING_GROUPS["following"]] = np.nan
    if p.created_at is None:
        feat["account_age_days"] = np.nan
    if p.has_profile_photo is None:
        feat["has_profile_photo"] = np.nan
    n = len(data.posts)
    if n == 0:
        feat[BEHAVIOUR_FEATURES] = np.nan
    elif n < 3:
        feat[TIMING_FEATURES] = np.nan
    if not any(post.likes is not None for post in data.posts):
        feat[MISSING_GROUPS["likes"]] = np.nan
    return feat


# Skala minimum agar selisih kecil (mis. 1% teks berulang) tidak dianggap mencurigakan
# hanya karena hampir semua pengguna biasa bernilai 0.
MIN_SCALE = {
    "self_duplicate_ratio": 0.05, "burst_ratio": 0.05, "night_ratio": 0.05, "repost_ratio": 0.1,
    "top_hashtag_share": 0.1, "hashtags_per_post": 0.2, "lexical_diversity": 0.05,
    "username_trailing_digits": 1.0, "username_digit_ratio": 0.1, "bio_len": 20.0, "has_profile_photo": 0.34,
    "account_age_days": 120.0, "log_followers": 0.5, "log_following": 0.5, "follow_ratio": 0.5,
    "engagement_per_follower": 0.5, "reply_received_ratio": 0.05, "hour_entropy": 0.25,
    "median_interval_min": 0.5,
}


def _tail(v: float, f: str, solo: dict, direction: float) -> float | None:
    """Porsi akun real yang nilainya sama atau lebih ekstrem ke arah buzzer."""
    vals = solo.get("real_values", {}).get(f)
    if vals is None or len(vals) == 0:
        return None
    n = len(vals)
    below = np.searchsorted(vals, v, side="right") / n   # P(real <= v)
    above = 1 - np.searchsorted(vals, v, side="left") / n  # P(real >= v)
    if f in TWO_SIDED:
        return float(min(1.0, 2 * min(below, above)))
    if direction > 0:
        return float(above)
    if direction < 0:
        return float(below)
    return None


def _format_value(f: str, fmt, v: float, data: AccountData) -> str:
    if fmt is None and f == "follow_ratio":
        pr = data.profile
        return f"{pr.followers:,} : {pr.following:,}".replace(",", ".") if pr.followers is not None and \
            pr.following is not None else _num(v, 2)
    return fmt(v)


def _indicators(feat: pd.Series, solo: dict, data: AccountData) -> list[dict]:
    out = []
    for f, (label, fmt, why) in INDICATORS.items():
        v = feat.get(f)
        if v is None or (isinstance(v, float) and math.isnan(v)):
            out.append({"key": f, "label": label, "value": "tidak tersedia", "status": "na", "z": None,
                        "explanation": "Data ini tidak disediakan oleh sumber/platform."})
            continue
        med = solo["real_median"][f]
        direction = FORCED_DIRECTION.get(f, solo["direction"].get(f, 0) or 0)
        tail = _tail(v, f, solo, direction)
        # Selisih harus cukup berarti secara absolut, bukan hanya langka.
        meaningful = abs(v - med) >= MIN_SCALE.get(f, 0)
        status = "normal"
        if meaningful and tail is not None:
            status = "mencurigakan" if tail <= 0.03 else "waspada" if tail <= 0.10 else "normal"
        z_dir = round(-math.log10(max(tail, 1e-4)), 2) if tail is not None else 0.0
        value = _format_value(f, fmt, v, data)
        out.append({"key": f, "label": label, "value": value, "status": status, "z": z_dir,
                    "rarity": None if tail is None else round(tail, 3),
                    "explanation": why if status != "normal" else "Masih dalam rentang pengguna biasa.",
                    "importance": round(float(solo["importance"].get(f, 0)), 4)})
    return out


def _habits(data: AccountData, tz: str) -> dict:
    posts = sorted(data.posts, key=lambda p: p.created_at)
    if not posts:
        return {"n_posts": 0}
    local = [pd.Timestamp(p.created_at).tz_convert(tz) for p in posts]
    hours = [0] * 24
    week = [[0] * 24 for _ in range(7)]
    for t in local:
        hours[t.hour] += 1
        week[t.weekday()][t.hour] += 1

    gaps = [(b - a).total_seconds() / 60 for a, b in zip(local, local[1:])]
    buckets = [("< 1 mnt", 1), ("1–5 mnt", 5), ("5–30 mnt", 30), ("30 mnt–2 jam", 120), ("2–6 jam", 360),
               ("6–24 jam", 1440), ("1–7 hari", 10080), ("> 7 hari", float("inf"))]
    interval_hist = [{"label": lab, "count": 0} for lab, _ in buckets]
    for g in gaps:
        for i, (_, hi) in enumerate(buckets):
            if g < hi:
                interval_hist[i]["count"] += 1
                break

    daily = Counter(t.strftime("%Y-%m-%d") for t in local)
    start, end = local[0].normalize(), local[-1].normalize()
    days = pd.date_range(start, end, freq="D")
    if len(days) > 120:
        days = days[-120:]
    timeline = [{"date": d.strftime("%Y-%m-%d"), "count": daily.get(d.strftime("%Y-%m-%d"), 0)} for d in days]

    tags = Counter(h.lower() for p in posts for h in HASHTAG_RE.findall(p.text or ""))
    norm = Counter()
    sample = {}
    for p in posts:
        if p.is_repost:
            continue
        n = normalize_text(p.text)
        if len(n.split()) >= 4:
            norm[n] += 1
            sample.setdefault(n, p.text)
    duplicates = [{"text": sample[k][:280], "count": c} for k, c in norm.most_common(5) if c >= 2]

    own = [p for p in posts if not p.is_repost]
    likes = [p.likes for p in own if p.likes is not None]
    replies = [p.replies for p in own if p.replies is not None]
    views = [p.views for p in own if p.views is not None]
    span_days = max((local[-1] - local[0]).total_seconds() / 86400, 1 / 24)
    active_hours = sorted(range(24), key=lambda h: -hours[h])[:3]
    return {
        "n_posts": len(posts),
        "first_post": local[0].isoformat(), "last_post": local[-1].isoformat(),
        "span_days": round(span_days, 1),
        "posts_per_day": round(len(posts) / max(span_days, 1), 2),
        "repost_ratio": round(sum(p.is_repost for p in posts) / len(posts), 3),
        "avg_likes": round(float(np.mean(likes)), 1) if likes else None,
        "avg_replies": round(float(np.mean(replies)), 1) if replies else None,
        "avg_views": round(float(np.mean(views)), 1) if views else None,
        "busiest_hours": active_hours,
        "hours": hours, "weekday_hours": week, "intervals": interval_hist, "timeline": timeline,
        "top_hashtags": [{"tag": t, "count": c} for t, c in tags.most_common(10)],
        "duplicates": duplicates,
    }


def _confidence(data: AccountData, feat: pd.Series, bundle: dict) -> dict:
    reasons, score = [], 3
    n = len(data.posts)
    if n < 10:
        score -= 2
        reasons.append(f"Hanya {n} posting yang bisa dianalisis (ideal ≥ 30).")
    elif n < 30:
        score -= 1
        reasons.append(f"{n} posting dianalisis (ideal ≥ 30).")
    missing = int(feat.isna().sum())
    if missing >= 6:
        score -= 1
        reasons.append(f"{missing} dari {len(feat)} fitur tidak tersedia dari sumber ini.")
    if data.profile.platform in VIDEO_PLATFORMS:
        score -= 1
        reasons.append("Platform berbasis foto/video: pola posting berbeda dari platform teks yang dipakai melatih model.")
    if not data.capabilities.precise_time:
        score -= 1
        reasons.append("Waktu posting hanya perkiraan.")
    if not data.capabilities.chronological:
        score -= 1
        reasons.append("Sumber hanya memberi posting terpopuler, bukan yang terbaru.")
    if bundle.get("data_kind") == "synthetic":
        reasons.append("Model masih dilatih dengan data sintetis, belum data berlabel asli.")
        score = min(score, 2)
    level = "tinggi" if score >= 3 else "sedang" if score >= 2 else "rendah"
    if not reasons:
        reasons.append("Data cukup lengkap.")
    return {"level": level, "reasons": reasons}


def _verdict(p: float, threshold: float, confidence: str, coord_strong: bool) -> dict:
    high = min(max(threshold, 0.5) + 0.25, 0.95)
    if p >= high:
        v = ("Kemungkinan besar buzzer", "high")
    elif p >= threshold or coord_strong:
        v = ("Mencurigakan, perlu ditinjau", "review")
    elif p >= threshold * 0.5:
        v = ("Kemungkinan pengguna asli (ada sinyal lemah)", "weak")
    else:
        v = ("Kemungkinan pengguna asli", "low")
    if confidence == "rendah" and v[1] in ("high", "low"):
        v = (v[0] + " (data terbatas)", v[1])
    return {"label": v[0], "level": v[1]}


def _coordination(data: AccountData) -> dict:
    c = data.coordination
    if not c:
        return {"available": False, "strong": False,
                "note": "Pengecekan teks serupa di akun lain hanya tersedia lewat X API resmi."}
    strong_hits = [m for m in c.get("matches", []) if m.get("distinct_accounts", 0) >= 3 and any(
        o.get("minutes_apart") is not None and o["minutes_apart"] <= 60 for o in m.get("others", []))]
    return {**c, "strong": len(strong_hits) >= 1, "strong_count": len(strong_hits)}


def _now_local(tz: str) -> pd.Timestamp:
    return pd.Timestamp(datetime.now(timezone.utc)).tz_convert(tz).tz_localize(None)


def _report(data: AccountData, tz: str) -> dict:
    """Bagian laporan yang hanya berisi data, tanpa penilaian."""
    p = data.profile
    profile = data.profile_dict()
    if p.created_at:
        profile["created_at_local"] = pd.Timestamp(p.created_at).tz_convert(tz).strftime("%d %b %Y")
    return {
        "platform": p.platform,
        "source": {"id": data.source_id, "label": data.source_label, "official": data.official},
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "timezone": tz,
        "profile": profile,
        "habits": _habits(data, tz),
        "recent_posts": [{
            "text": (post.text or "")[:400], "created_at": pd.Timestamp(post.created_at).tz_convert(tz).isoformat(),
            "is_repost": post.is_repost, "likes": post.likes, "replies": post.replies, "reposts": post.reposts,
            "views": post.views, "url": post.url,
        } for post in sorted(data.posts, key=lambda x: x.created_at, reverse=True)[:12]],
        "notes": data.notes,
    }


def describe(data: AccountData, tz: str = "Asia/Jakarta") -> dict:
    """Laporan untuk web: data dan pola posting saja, tanpa skor, status, atau label buzzer."""
    feat = compute_features(data, tz, _now_local(tz))
    indicators = [{"key": f, "label": label, "value": None if pd.isna(feat[f]) else _format_value(f, fmt, feat[f], data)}
                  for f, (label, fmt, _) in INDICATORS.items()]
    return {**_report(data, tz), "indicators": indicators, "coordination": data.coordination}


def analyze(data: AccountData, bundle: dict, tz: str = "Asia/Jakarta") -> dict:
    solo = bundle["solo"]
    feat = compute_features(data, tz, _now_local(tz))
    proba = float(solo["model"].predict_proba(pd.DataFrame([feat[solo["features"]]]))[0, 1])
    indicators = _indicators(feat, solo, data)
    coordination = _coordination(data)
    if coordination.get("available") and coordination.get("matches"):
        n = coordination.get("strong_count", 0)
        indicators.insert(0, {
            "key": "coordination", "label": "Teks identik di akun lain",
            "value": f"{len(coordination['matches'])} dari {coordination.get('checked', 0)} teks dicek",
            "status": "mencurigakan" if n else "waspada", "z": None,
            "explanation": "Teks yang sama persis juga diposting akun lain" +
                           (" dalam selisih ≤ 60 menit (pola terkoordinasi)." if n else "."),
        })
    confidence = _confidence(data, feat, bundle)
    flagged = sorted([i for i in indicators if i["status"] in ("mencurigakan", "waspada")],
                     key=lambda i: (i["status"] != "mencurigakan", -(i.get("z") or 0) * (i.get("importance") or 0.01)))
    return {
        **_report(data, tz),
        "score": {"probability": round(proba, 3), "threshold": round(solo["threshold"], 3),
                  **_verdict(proba, solo["threshold"], confidence["level"], coordination.get("strong", False))},
        "confidence": confidence,
        "reasons": [f"{i['label']}: {i['value']}. {i['explanation']}" for i in flagged[:4]],
        "indicators": indicators,
        "coordination": coordination,
        "model": {"data_kind": bundle.get("data_kind", "labeled"), "metrics": solo.get("metrics", {})},
    }


USERNAME_RE = re.compile(r"^[A-Za-z0-9._\-]{1,64}$")
