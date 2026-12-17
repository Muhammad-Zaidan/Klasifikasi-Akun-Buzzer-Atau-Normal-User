"""Ekstraksi fitur per akun dari dua tabel: akun (profil) dan posting.

Format input
------------
accounts.csv
    account_id, username, created_at, followers_count, following_count,
    bio, has_profile_photo, [label]      # label: 1 = buzzer, 0 = real (opsional)

posts.csv
    account_id, post_id, created_at, text, is_repost, likes, replies, reposts

Tiga kelompok fitur:
1. Profil      : umur akun, rasio follower/following, pola username, bio, foto.
2. Perilaku    : frekuensi posting, keteraturan jeda, jam aktif, rasio repost,
                 keberagaman kata, duplikasi teks sendiri, engagement.
3. Koordinasi  : seberapa sering teks yang (hampir) sama atau hashtag yang sama
                 diposting banyak akun lain dalam jendela waktu sempit.
                 Ini sinyal terkuat buzzer: mereka bekerja berkelompok.

Fitur koordinasi dihitung relatif terhadap seluruh posting yang diberikan,
jadi makin lengkap data posting (banyak akun, rentang waktu sama), makin
bermakna fiturnya.
"""

from __future__ import annotations

import re

import numpy as np
import pandas as pd

URL_RE = re.compile(r"https?://\S+")
MENTION_RE = re.compile(r"@\w+")
HASHTAG_RE = re.compile(r"#(\w+)")
WORD_RE = re.compile(r"[a-z0-9]+")

# Jendela waktu (menit) untuk menganggap dua posting "serentak".
SYNC_WINDOW_MIN = 10
# Jendela waktu (menit) untuk teks yang mirip, dan panjang potongan kata.
TEXT_WINDOW_MIN = 60
SHINGLE_LEN = 4
# Minimal jumlah akun lain yang memposting hal sama agar dianggap terkoordinasi.
COORD_MIN_OTHERS = 3

FEATURE_COLUMNS = [
    # profil
    "account_age_days",
    "log_followers",
    "log_following",
    "follow_ratio",
    "username_len",
    "username_digit_ratio",
    "username_trailing_digits",
    "bio_len",
    "has_profile_photo",
    # perilaku
    "n_posts",
    "posts_per_day",
    "repost_ratio",
    "hashtags_per_post",
    "mentions_per_post",
    "url_ratio",
    "lexical_diversity",
    "self_duplicate_ratio",
    "top_hashtag_share",
    "interval_cv",
    "median_interval_min",
    "burst_ratio",
    "hour_entropy",
    "night_ratio",
    "engagement_per_follower",
    "reply_received_ratio",
    # koordinasi
    "coord_text_ratio",
    "coord_hashtag_sync_ratio",
    "coord_partner_count",
]

SOLO_FEATURES = [c for c in FEATURE_COLUMNS if not c.startswith("coord_")]

# Nama kemampuan sumber (sources.base.Capabilities) -> fitur yang jadi tidak diketahui.
MISSING_GROUPS: dict[str, list[str]] = {
    "followers": ["log_followers", "follow_ratio", "engagement_per_follower"],
    "following": ["log_following", "follow_ratio"],
    "created_at": ["account_age_days"],
    "likes": ["engagement_per_follower", "reply_received_ratio"],
    "reposts": ["repost_ratio"],
    "profile_photo": ["has_profile_photo"],
    "hashtag_signal": ["hashtags_per_post", "top_hashtag_share"],
    "precise_time": ["interval_cv", "median_interval_min", "burst_ratio", "hour_entropy", "night_ratio"],
    # Sumber yang hanya memberi posting terpopuler: frekuensi & jarak antar-posting tidak bermakna.
    "chronological": ["posts_per_day", "interval_cv", "median_interval_min", "burst_ratio"],
}


def normalize_text(text: str) -> str:
    """Teks dinormalisasi agar variasi kecil (URL, mention, tanda baca,
    angka) tidak membuat dua template buzzer terlihat berbeda."""
    t = str(text).lower()
    t = URL_RE.sub(" ", t)
    t = MENTION_RE.sub(" ", t)
    t = HASHTAG_RE.sub(" ", t)  # hashtag dihitung terpisah
    t = re.sub(r"\d+", " ", t)
    words = WORD_RE.findall(t)
    return " ".join(words)


def _entropy(counts: np.ndarray) -> float:
    total = counts.sum()
    if total == 0:
        return 0.0
    p = counts[counts > 0] / total
    return float(-(p * np.log2(p)).sum())


def _prepare_posts(posts: pd.DataFrame) -> pd.DataFrame:
    p = posts.copy()
    p["created_at"] = pd.to_datetime(p["created_at"])
    p["text"] = p["text"].fillna("").astype(str)
    p["is_repost"] = p["is_repost"].astype(bool)
    for col in ("likes", "replies", "reposts"):
        p[col] = pd.to_numeric(p.get(col, 0), errors="coerce").fillna(0)
    p["norm"] = p["text"].map(normalize_text)
    p["hashtags"] = p["text"].map(lambda t: [h.lower() for h in HASHTAG_RE.findall(t)])
    p["n_hashtags"] = p["hashtags"].map(len)
    p["n_mentions"] = p["text"].map(lambda t: len(MENTION_RE.findall(t)))
    p["has_url"] = p["text"].str.contains(URL_RE)
    p["bucket"] = p["created_at"].dt.floor(f"{SYNC_WINDOW_MIN}min")
    return p


def _shingles(norm: str) -> list[str]:
    words = norm.split()
    return list({" ".join(words[i:i + SHINGLE_LEN]) for i in range(len(words) - SHINGLE_LEN + 1)})


def _coordination_features(p: pd.DataFrame) -> pd.DataFrame:
    """Hitung fitur koordinasi lintas akun."""
    # 1) Teks (hampir) sama yang diposting banyak akun dalam jam yang sama.
    #    Dibandingkan per potongan 4 kata berurutan (shingle), sehingga template
    #    yang diberi kata pembuka/penutup berbeda tetap terdeteksi. Posting
    #    pendek (< 4 kata) otomatis diabaikan.
    sh = p[["post_id", "account_id", "created_at"]].copy()
    sh["hour"] = sh["created_at"].dt.floor(f"{TEXT_WINDOW_MIN}min")
    sh["sh"] = p["norm"].map(_shingles)
    sh = sh.explode("sh").dropna(subset=["sh"])
    if len(sh):
        n_acc = sh.groupby(["sh", "hour"])["account_id"].nunique().rename("n_acc_text")
        sh = sh.join(n_acc, on=["sh", "hour"])
        p = p.join(sh.groupby("post_id")["n_acc_text"].max(), on="post_id")
    else:
        p["n_acc_text"] = np.nan
    p["n_acc_text"] = p["n_acc_text"].fillna(1)
    p["coord_text"] = (p["n_acc_text"] - 1) >= COORD_MIN_OTHERS

    # 2) Hashtag yang sama, di jendela waktu yang sama, oleh banyak akun.
    ht = p[["post_id", "account_id", "bucket", "hashtags"]].explode("hashtags")
    ht = ht.dropna(subset=["hashtags"])
    if len(ht):
        sync_counts = (
            ht.groupby(["hashtags", "bucket"])["account_id"].nunique().rename("n_acc_sync")
        )
        ht = ht.join(sync_counts, on=["hashtags", "bucket"])
        post_sync = ht.groupby("post_id")["n_acc_sync"].max()
        p = p.join(post_sync, on="post_id")
    else:
        p["n_acc_sync"] = np.nan
    p["n_acc_sync"] = p["n_acc_sync"].fillna(1)
    p["coord_sync"] = (p["n_acc_sync"] - 1) >= COORD_MIN_OTHERS

    # 3) Jumlah "rekan" unik: akun lain yang memposting teks mirip di jam yang sama.
    if len(sh):
        dup = sh[(sh["n_acc_text"] - 1) >= COORD_MIN_OTHERS][["account_id", "sh", "hour"]].drop_duplicates()
        pairs = dup.merge(dup, on=["sh", "hour"])
        pairs = pairs[pairs["account_id_x"] != pairs["account_id_y"]]
        partners = pairs.groupby("account_id_x")["account_id_y"].nunique()
    else:
        partners = pd.Series(dtype=float)

    out = p.groupby("account_id").agg(
        coord_text_ratio=("coord_text", "mean"),
        coord_hashtag_sync_ratio=("coord_sync", "mean"),
    )
    out["coord_partner_count"] = np.log1p(partners.reindex(out.index).fillna(0))
    return out


def _behaviour_features(g: pd.DataFrame) -> dict:
    g = g.sort_values("created_at")
    n = len(g)
    span_days = max((g["created_at"].iloc[-1] - g["created_at"].iloc[0]).total_seconds() / 86400, 1.0)

    gaps = g["created_at"].diff().dt.total_seconds().dropna().to_numpy() / 60
    if len(gaps) >= 2 and gaps.mean() > 0:
        interval_cv = float(gaps.std() / gaps.mean())
        median_gap = float(np.median(gaps))
        burst = float((gaps < 2).mean())
    else:
        interval_cv, median_gap, burst = 0.0, 1440.0, 0.0

    hours = np.bincount(g["created_at"].dt.hour, minlength=24)

    own = g[~g["is_repost"]]
    words = " ".join(own["norm"]).split()
    lexical = len(set(words)) / len(words) if words else 0.0
    self_dup = 1 - own["norm"].nunique() / len(own) if len(own) else 0.0

    tags = [h for hs in g["hashtags"] for h in hs]
    top_tag_share = pd.Series(tags).value_counts(normalize=True).iloc[0] if tags else 0.0

    return {
        "n_posts": n,
        "posts_per_day": n / span_days,
        "repost_ratio": g["is_repost"].mean(),
        "hashtags_per_post": g["n_hashtags"].mean(),
        "mentions_per_post": g["n_mentions"].mean(),
        "url_ratio": g["has_url"].mean(),
        "lexical_diversity": lexical,
        "self_duplicate_ratio": self_dup,
        "top_hashtag_share": top_tag_share,
        "interval_cv": interval_cv,
        "median_interval_min": np.log1p(median_gap),
        "burst_ratio": burst,
        "hour_entropy": _entropy(hours),
        "night_ratio": hours[0:5].sum() / n,
        "_avg_likes": own["likes"].mean() if len(own) else 0.0,
        "_avg_replies": own["replies"].mean() if len(own) else 0.0,
    }


BEHAVIOUR_KEYS = [
    "n_posts", "posts_per_day", "repost_ratio", "hashtags_per_post", "mentions_per_post", "url_ratio",
    "lexical_diversity", "self_duplicate_ratio", "top_hashtag_share", "interval_cv", "median_interval_min",
    "burst_ratio", "hour_entropy", "night_ratio", "_avg_likes", "_avg_replies",
]


def _username_features(username: str) -> dict:
    u = str(username)
    digits = sum(c.isdigit() for c in u)
    trailing = len(u) - len(u.rstrip("0123456789"))
    return {
        "username_len": len(u),
        "username_digit_ratio": digits / len(u) if u else 0.0,
        "username_trailing_digits": trailing,
    }


def build_features(
    accounts: pd.DataFrame,
    posts: pd.DataFrame,
    reference_date: str | pd.Timestamp | None = None,
) -> pd.DataFrame:
    """Kembalikan DataFrame satu baris per akun (index = account_id),
    berisi kolom FEATURE_COLUMNS (+ kolom `label` jika ada di input)."""
    acc = accounts.copy().set_index("account_id")
    acc["created_at"] = pd.to_datetime(acc["created_at"])
    p = _prepare_posts(posts)

    if reference_date is None:
        reference_date = p["created_at"].max() if len(p) else pd.Timestamp.now()
    reference_date = pd.Timestamp(reference_date)

    behaviour = pd.DataFrame(
        {aid: _behaviour_features(g) for aid, g in p.groupby("account_id")}
    ).T
    # Pastikan kolom ada walaupun tidak ada posting sama sekali.
    behaviour = behaviour.reindex(columns=BEHAVIOUR_KEYS)
    coord = _coordination_features(p)

    feat = pd.DataFrame(index=acc.index)
    feat["account_age_days"] = (reference_date - acc["created_at"]).dt.days.clip(lower=0)
    followers = pd.to_numeric(acc["followers_count"], errors="coerce").fillna(0)
    following = pd.to_numeric(acc["following_count"], errors="coerce").fillna(0)
    feat["log_followers"] = np.log1p(followers)
    feat["log_following"] = np.log1p(following)
    feat["follow_ratio"] = np.log1p(followers) - np.log1p(following)
    feat = feat.join(pd.DataFrame([_username_features(u) for u in acc["username"]], index=acc.index))
    feat["bio_len"] = acc["bio"].fillna("").astype(str).str.len()
    feat["has_profile_photo"] = acc["has_profile_photo"].astype(float)

    feat = feat.join(behaviour).join(coord)
    feat["engagement_per_follower"] = np.log1p(feat["_avg_likes"].astype(float)) - np.log1p(followers)
    feat["reply_received_ratio"] = feat["_avg_replies"].astype(float) / (feat["_avg_likes"].astype(float) + 1)

    # Akun tanpa posting: isi nilai netral.
    feat = feat.reindex(columns=FEATURE_COLUMNS).astype(float).fillna(0.0)
    if "label" in acc.columns:
        feat["label"] = acc["label"].astype(int)
    if "group" in acc.columns:
        feat["group"] = acc["group"]
    return feat
