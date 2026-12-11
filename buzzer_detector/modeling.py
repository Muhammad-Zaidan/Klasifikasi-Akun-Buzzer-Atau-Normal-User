"""Pelatihan model.

Ada dua model dalam satu file bundle:
- "full" : memakai fitur koordinasi lintas akun; untuk analisis banyak akun sekaligus (predict.py).
- "solo" : tanpa fitur koordinasi; untuk menganalisis SATU akun (web). Dilatih dengan
           sebagian fitur sengaja dihilangkan (NaN) karena tiap platform menyediakan data
           yang berbeda (mis. Instagram tidak memberi tanggal pembuatan akun). Model
           HistGradientBoosting menangani NaN secara native, jadi data yang tidak ada
           dianggap "tidak diketahui", bukan nol.
"""

from __future__ import annotations

import random
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.metrics import average_precision_score, precision_recall_curve, roc_auc_score
from sklearn.model_selection import GroupShuffleSplit, StratifiedShuffleSplit

from .features import FEATURE_COLUMNS, build_features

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
}


def split_indices(feat: pd.DataFrame, seed: int):
    y = feat["label"].to_numpy()
    if "group" in feat.columns:
        return next(GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=seed).split(feat, y, feat["group"]))
    return next(StratifiedShuffleSplit(n_splits=1, test_size=0.25, random_state=seed).split(feat, y))


def augment_missing(X: pd.DataFrame, y: np.ndarray, seed: int, copies: int = 3, p: float = 0.35):
    """Gandakan data; di tiap salinan, kelompok fitur dihilangkan acak (seperti platform nyata)."""
    rng = np.random.default_rng(seed)
    Xs, ys = [X], [y]
    for _ in range(copies):
        Xc = X.copy()
        for cols in MISSING_GROUPS.values():
            mask = rng.random(len(Xc)) < p
            Xc.loc[mask, cols] = np.nan
        Xs.append(Xc)
        ys.append(y)
    return pd.concat(Xs, ignore_index=True), np.concatenate(ys)


def _hgb(seed: int):
    return HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, class_weight="balanced",
                                          random_state=seed)


def _best_f1_threshold(y, proba) -> float:
    prec, rec, thr = precision_recall_curve(y, proba)
    f1 = 2 * prec[:-1] * rec[:-1] / np.clip(prec[:-1] + rec[:-1], 1e-9, None)
    return float(thr[np.argmax(f1)])


def train_solo(feat: pd.DataFrame, seed: int = 42, verbose: bool = True) -> dict:
    X, y = feat[SOLO_FEATURES], feat["label"].to_numpy()
    tr, te = split_indices(feat, seed)
    Xtr, ytr = augment_missing(X.iloc[tr].reset_index(drop=True), y[tr], seed)
    model = _hgb(seed).fit(Xtr, ytr)

    # Evaluasi pada data uji lengkap dan data uji dengan fitur hilang.
    Xte_missing, yte_missing = augment_missing(X.iloc[te].reset_index(drop=True), y[te], seed + 1, copies=1, p=0.5)
    Xte_missing, yte_missing = Xte_missing.iloc[len(te):], yte_missing[len(te):]
    p_full = model.predict_proba(X.iloc[te])[:, 1]
    p_miss = model.predict_proba(Xte_missing)[:, 1]
    metrics = {
        "roc_auc": float(roc_auc_score(y[te], p_full)), "pr_auc": float(average_precision_score(y[te], p_full)),
        "roc_auc_missing": float(roc_auc_score(yte_missing, p_miss)),
        "pr_auc_missing": float(average_precision_score(yte_missing, p_miss)),
        "n_train_accounts": int(len(tr)), "n_test_accounts": int(len(te)),
    }
    threshold = _best_f1_threshold(np.concatenate([y[te], yte_missing]), np.concatenate([p_full, p_miss]))
    imp = permutation_importance(model, X.iloc[te], y[te], scoring="average_precision", n_repeats=5,
                                 random_state=seed, n_jobs=-1)
    importance = pd.Series(imp.importances_mean, index=SOLO_FEATURES).clip(lower=0)
    if verbose:
        print(f"[solo] ROC-AUC {metrics['roc_auc']:.3f} | PR-AUC {metrics['pr_auc']:.3f} | "
              f"dengan fitur hilang: ROC-AUC {metrics['roc_auc_missing']:.3f} | ambang {threshold:.2f}")

    Xall, yall = augment_missing(X.reset_index(drop=True), y, seed)
    final = _hgb(seed).fit(Xall, yall)
    real, buzz = X[y == 0], X[y == 1]
    iqr = (real.quantile(0.75) - real.quantile(0.25))
    iqr = iqr.where(iqr > 1e-6, real.std().where(real.std() > 1e-6, 1.0))
    direction = np.sign(buzz.median() - real.median())
    direction = direction.where(direction != 0, np.sign(buzz.mean() - real.mean())).fillna(0)
    return {
        "model": final, "features": SOLO_FEATURES, "threshold": threshold, "metrics": metrics,
        "importance": importance.to_dict(), "real_median": real.median().to_dict(),
        "real_iqr": iqr.to_dict(), "real_q90": real.quantile(0.9).to_dict(), "real_q10": real.quantile(0.1).to_dict(),
        "direction": direction.to_dict(),
        # Sebaran nilai akun real, untuk menghitung seberapa "langka" nilai sebuah akun.
        "real_values": {c: np.sort(real[c].dropna().to_numpy()) for c in SOLO_FEATURES},
    }


def bootstrap_model(path: str | Path, seed: int = 42, verbose: bool = True) -> dict:
    """Latih model dari data sintetis (dipakai bila model.joblib belum ada)."""
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import generate_synthetic as gs

    if verbose:
        print("Model belum ada: membuat data sintetis dan melatih model (sekitar 1 menit) ...")
    rng, np_rng = random.Random(seed), np.random.default_rng(seed)
    ra, rp = gs.gen_real_users(1500, rng, np_rng, 0)
    ba, bp = gs.gen_buzzers(500, rng, np_rng, 1500)
    accounts = pd.DataFrame(ra + ba)
    flip = np_rng.random(len(accounts)) < 0.03
    accounts.loc[flip, "label"] = 1 - accounts.loc[flip, "label"]
    feat = build_features(accounts, pd.DataFrame(rp + bp))

    X, y = feat[FEATURE_COLUMNS], feat["label"].to_numpy()
    full = _hgb(seed).fit(X, y)
    tr, te = split_indices(feat, seed)
    thr = _best_f1_threshold(y[te], _hgb(seed).fit(X.iloc[tr], y[tr]).predict_proba(X.iloc[te])[:, 1])
    real = X[y == 0]
    bundle = {
        "model": full, "model_name": "gradient_boosting", "features": FEATURE_COLUMNS, "threshold": thr,
        "importance": {c: 0.0 for c in FEATURE_COLUMNS},
        "real_median": real.median().to_dict(),
        "real_iqr": (real.quantile(0.75) - real.quantile(0.25)).replace(0, 1e-6).to_dict(),
        "solo": train_solo(feat, seed, verbose), "data_kind": "synthetic",
    }
    joblib.dump(bundle, path)
    if verbose:
        print(f"Model tersimpan -> {path}")
    return bundle


def load_bundle(path: str | Path, auto_train: bool = True) -> dict:
    path = Path(path)
    if path.exists():
        bundle = joblib.load(path)
        if "solo" in bundle:
            return bundle
        if not auto_train:
            raise RuntimeError(f"{path} dibuat versi lama (tanpa model 'solo'). Jalankan ulang train.py.")
    elif not auto_train:
        raise FileNotFoundError(path)
    return bootstrap_model(path)
