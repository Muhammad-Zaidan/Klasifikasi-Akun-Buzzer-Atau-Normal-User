"""Skor akun baru dengan model yang sudah dilatih.

    python predict.py --model model.joblib --accounts baru/accounts.csv --posts baru/posts.csv --out hasil.csv

Hasil berupa probabilitas, kategori, dan alasan utama per akun.
Ingat: ini alat bantu penyaringan, bukan vonis. Tinjau manual sebelum
menyimpulkan sebuah akun adalah buzzer.
"""

from __future__ import annotations

import argparse

import joblib
import pandas as pd

from buzzer_detector.features import build_features

REASONS = {
    "account_age_days": ("akun masih baru", "akun sudah lama"),
    "log_followers": ("follower sedikit", "follower banyak"),
    "log_following": ("mengikuti sangat sedikit akun", "mengikuti sangat banyak akun"),
    "follow_ratio": ("following jauh lebih banyak dari follower", "follower jauh lebih banyak dari following"),
    "username_digit_ratio": (None, "username banyak angka"),
    "username_trailing_digits": (None, "username diakhiri deretan angka"),
    "bio_len": ("bio kosong/pendek", None),
    "has_profile_photo": ("tanpa foto profil", None),
    "posts_per_day": ("jarang posting", "posting sangat sering"),
    "repost_ratio": (None, "mayoritas repost"),
    "hashtags_per_post": (None, "banyak hashtag per posting"),
    "lexical_diversity": ("kosakata sangat seragam", None),
    "self_duplicate_ratio": (None, "sering mengulang teks sendiri"),
    "top_hashtag_share": (None, "terpaku pada satu hashtag"),
    "interval_cv": ("jeda posting terlalu teratur", "posting bergerombol (bursty)"),
    "burst_ratio": (None, "banyak posting beruntun < 2 menit"),
    "hour_entropy": ("jam aktif sempit", None),
    "night_ratio": (None, "banyak aktif dini hari"),
    "engagement_per_follower": (None, "like tinggi dibanding jumlah follower"),
    "coord_text_ratio": (None, "teks mirip dengan banyak akun lain di jam yang sama"),
    "coord_hashtag_sync_ratio": (None, "hashtag sama, serentak dengan banyak akun"),
    "coord_partner_count": (None, "terhubung dengan banyak akun berteks serupa"),
}


def category(p: float, threshold: float) -> str:
    if p >= max(threshold, 0.5) + 0.2:
        return "kemungkinan besar buzzer"
    if p >= threshold:
        return "mencurigakan - perlu ditinjau"
    if p >= threshold * 0.5:
        return "kemungkinan real (ada sinyal lemah)"
    return "kemungkinan real"


def explain(row: pd.Series, bundle: dict, k: int = 3) -> str:
    scored = []
    for f, (low_txt, high_txt) in REASONS.items():
        z = (row[f] - bundle["real_median"][f]) / bundle["real_iqr"][f]
        txt = high_txt if z > 0 else low_txt
        if txt is None or abs(z) < 1.5:
            continue
        scored.append((abs(z) * max(bundle["importance"].get(f, 0), 1e-4), txt))
    scored.sort(reverse=True)
    return "; ".join(t for _, t in scored[:k]) or "-"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="model.joblib")
    ap.add_argument("--accounts", required=True)
    ap.add_argument("--posts", required=True)
    ap.add_argument("--out", default="hasil.csv")
    args = ap.parse_args()

    bundle = joblib.load(args.model)
    accounts = pd.read_csv(args.accounts)
    feat = build_features(accounts, pd.read_csv(args.posts))
    proba = bundle["model"].predict_proba(feat[bundle["features"]])[:, 1]

    usernames = accounts.set_index("account_id")["username"]
    out = pd.DataFrame({
        "account_id": feat.index,
        "username": usernames.reindex(feat.index).to_numpy(),
        "buzzer_probability": proba.round(3),
        "kategori": [category(p, bundle["threshold"]) for p in proba],
        "alasan_utama": [explain(feat.loc[a], bundle) if p >= bundle["threshold"] * 0.5 else "-"
                         for a, p in zip(feat.index, proba)],
    })
    if "label" in feat.columns:
        out["label"] = feat["label"].to_numpy()
    out = out.sort_values("buzzer_probability", ascending=False)
    out.to_csv(args.out, index=False)

    print(out["kategori"].value_counts().to_string())
    print("\n10 akun paling mencurigakan:")
    with pd.option_context("display.max_colwidth", 80, "display.width", 200):
        print(out.head(10).drop(columns=[c for c in ["label"] if c in out]).to_string(index=False))
    print(f"\nHasil lengkap -> {args.out}")


if __name__ == "__main__":
    main()
