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

import logging
import os
import random
from pathlib import Path

import joblib
import numpy as np
import sklearn
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.metrics import average_precision_score, precision_recall_curve, roc_auc_score
from sklearn.model_selection import (GroupShuffleSplit, StratifiedGroupKFold, StratifiedKFold,
                                     StratifiedShuffleSplit)

from .features import FEATURE_COLUMNS, build_features

log = logging.getLogger(__name__)

SOLO_FEATURES = [c for c in FEATURE_COLUMNS if not c.startswith("coord_")]

# Nama kemampuan sumber (sources.base.Capabilities) -> fitur yang jadi tidak diketahui.
# Naikkan jika cara melatih model "solo" berubah; model sintetis lama akan dilatih ulang otomatis.
SCHEMA_VERSION = 3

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


# Pengaman ambang: alat ini dipakai untuk menilai orang, jadi salah tuduh dibatasi.
MAX_FALSE_POSITIVE_RATE = 0.10   # maks. 10% pengguna asli melewati ambang "perlu ditinjau"
THRESHOLD_RANGE = (0.15, 0.85)


def choose_threshold(y, proba) -> float:
    """Ambang F1 terbaik, dinaikkan bila terlalu banyak pengguna asli ikut tertandai, lalu dijepit ke
    rentang wajar agar tidak ekstrem pada data kecil."""
    y, proba = np.asarray(y), np.asarray(proba)
    t = _best_f1_threshold(y, proba)
    real = proba[y == 0]
    if len(real):
        t = max(t, float(np.quantile(real, 1 - MAX_FALSE_POSITIVE_RATE)))
    return float(np.clip(t, *THRESHOLD_RANGE))


def cv_folds(feat: pd.DataFrame, y: np.ndarray, seed: int, k: int = 5) -> list:
    """Lipatan validasi silang; akun satu tim buzzer selalu berada di lipatan yang sama."""
    if "group" in feat.columns:
        groups = feat["group"].to_numpy()
        n_groups_min = min(len(set(groups[y == c])) for c in (0, 1))
        k = max(2, min(k, n_groups_min))
        return list(StratifiedGroupKFold(n_splits=k, shuffle=True, random_state=seed).split(feat, y, groups))
    k = max(2, min(k, int(np.bincount(y).min())))
    return list(StratifiedKFold(n_splits=k, shuffle=True, random_state=seed).split(feat, y))


def train_solo(feat: pd.DataFrame, seed: int = 42, verbose: bool = True) -> dict:
    X, y = feat[SOLO_FEATURES].reset_index(drop=True), feat["label"].to_numpy()
    folds = cv_folds(feat, y, seed)

    # Prediksi out-of-fold: tiap akun dinilai model yang tidak pernah melihatnya, dilatih dengan cara
    # yang sama persis seperti model final. Dipakai untuk metrik dan untuk memilih ambang.
    oof = np.full(len(X), np.nan)
    miss_y, miss_p = [], []
    importance = None
    for i, (tr, te) in enumerate(folds):
        Xtr, ytr = augment_missing(X.iloc[tr].reset_index(drop=True), y[tr], seed + i)
        model = _hgb(seed).fit(Xtr, ytr)
        oof[te] = model.predict_proba(X.iloc[te])[:, 1]
        Xm, ym = augment_missing(X.iloc[te].reset_index(drop=True), y[te], seed + 100 + i, copies=1, p=0.5)
        miss_p.append(model.predict_proba(Xm.iloc[len(te):])[:, 1])
        miss_y.append(ym[len(te):])
        if i == 0:
            imp = permutation_importance(model, X.iloc[te], y[te], scoring="average_precision", n_repeats=5,
                                         random_state=seed, n_jobs=-1)
            importance = pd.Series(imp.importances_mean, index=SOLO_FEATURES).clip(lower=0)
    p_miss, y_miss = np.concatenate(miss_p), np.concatenate(miss_y)
    metrics = {
        "roc_auc": float(roc_auc_score(y, oof)), "pr_auc": float(average_precision_score(y, oof)),
        "roc_auc_missing": float(roc_auc_score(y_miss, p_miss)),
        "pr_auc_missing": float(average_precision_score(y_miss, p_miss)),
        "n_accounts": int(len(X)), "cv_folds": len(folds),
    }
    threshold = choose_threshold(np.concatenate([y, y_miss]), np.concatenate([oof, p_miss]))
    flagged_real = float(np.mean(oof[y == 0] >= threshold)) if (y == 0).any() else 0.0
    recall = float(np.mean(oof[y == 1] >= threshold)) if (y == 1).any() else 0.0
    metrics.update({"false_positive_rate": flagged_real, "recall": recall})
    if verbose:
        print(f"[solo] {len(folds)}-fold CV: ROC-AUC {metrics['roc_auc']:.3f} | PR-AUC {metrics['pr_auc']:.3f} | "
              f"dengan fitur hilang: ROC-AUC {metrics['roc_auc_missing']:.3f} | ambang {threshold:.2f} "
              f"(menangkap {recall:.0%} buzzer, salah tandai {flagged_real:.0%} pengguna asli)")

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
        "schema": SCHEMA_VERSION,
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
        "sklearn_version": sklearn.__version__,
    }
    save_bundle(bundle, path)
    if verbose:
        print(f"Model tersimpan -> {path}")
    return bundle


def save_bundle(bundle: dict, path: str | Path) -> None:
    """Tulis ke berkas sementara lalu ganti nama, agar berkas model tidak pernah setengah jadi."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    joblib.dump(bundle, tmp)
    os.replace(tmp, path)


def load_bundle(path: str | Path, auto_train: bool = True) -> dict:
    path = Path(path)
    if path.exists():
        try:
            bundle = joblib.load(path)
        except Exception as e:  # berkas rusak / beda versi pustaka
            if not auto_train:
                raise RuntimeError(f"{path} tidak bisa dibaca ({e}). Jalankan ulang train.py.") from e
            log.warning("Model %s tidak bisa dibaca (%s); melatih ulang.", path, e)
            return bootstrap_model(path)
        if isinstance(bundle, dict) and "solo" in bundle:
            outdated = (bundle["solo"].get("schema", 1) < SCHEMA_VERSION
                        # Model pickle dari versi scikit-learn lain bisa termuat tapi berperilaku berbeda.
                        or bundle.get("sklearn_version") != sklearn.__version__)
            if outdated and bundle.get("data_kind") == "synthetic" and auto_train:
                log.warning("Model sintetis %s dibuat dengan versi lain; melatih ulang.", path)
                return bootstrap_model(path)
            if outdated:
                log.warning("Model %s dilatih dengan versi kode/scikit-learn lain; sebaiknya jalankan ulang "
                            "train.py.", path)
            return bundle
        if not auto_train:
            raise RuntimeError(f"{path} dibuat versi lama (tanpa model 'solo'). Jalankan ulang train.py.")
    elif not auto_train:
        raise FileNotFoundError(path)
    return bootstrap_model(path)
