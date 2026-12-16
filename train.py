"""Latih model pendeteksi buzzer dari data berlabel.

    python train.py --accounts data/accounts.csv --posts data/posts.csv --model model.joblib

Kolom `label` di accounts.csv wajib (1 = buzzer, 0 = real).
Kolom `group` opsional tapi SANGAT disarankan: isi dengan ID jaringan/tim buzzer
(akun real boleh unik per akun). Dengan `group`, data uji berisi tim yang tidak
pernah dilihat saat training, sehingga skor tidak "bocor" karena model sekadar
menghafal template satu tim.
"""

from __future__ import annotations

import argparse
import json

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (average_precision_score, classification_report, confusion_matrix,
                             precision_recall_curve, roc_auc_score)
from sklearn.model_selection import GroupShuffleSplit, StratifiedShuffleSplit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from buzzer_detector.features import FEATURE_COLUMNS, build_features
from buzzer_detector.modeling import save_bundle, train_solo


def split(feat: pd.DataFrame, seed: int):
    y = feat["label"].to_numpy()
    if "group" in feat.columns:
        splitter = GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=seed)
        return next(splitter.split(feat, y, groups=feat["group"]))
    splitter = StratifiedShuffleSplit(n_splits=1, test_size=0.25, random_state=seed)
    return next(splitter.split(feat, y))


def candidates(seed: int):
    return {
        "logistic_regression": make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, class_weight="balanced")),
        "random_forest": RandomForestClassifier(n_estimators=400, min_samples_leaf=2, class_weight="balanced",
                                                n_jobs=-1, random_state=seed),
        "gradient_boosting": HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05,
                                                            class_weight="balanced", random_state=seed),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--accounts", required=True)
    ap.add_argument("--posts", required=True)
    ap.add_argument("--model", default="model.joblib")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--data-kind", choices=["labeled", "synthetic"], default="labeled",
                    help="tandai apakah data training asli berlabel atau sintetis (ditampilkan di web)")
    args = ap.parse_args()

    accounts = pd.read_csv(args.accounts)
    posts = pd.read_csv(args.posts)
    if "label" not in accounts.columns:
        raise SystemExit("accounts.csv harus punya kolom 'label' (1 = buzzer, 0 = real).")

    print("Mengekstrak fitur ...")
    feat = build_features(accounts, posts)
    X, y = feat[FEATURE_COLUMNS], feat["label"].to_numpy()
    train_idx, test_idx = split(feat, args.seed)
    Xtr, Xte, ytr, yte = X.iloc[train_idx], X.iloc[test_idx], y[train_idx], y[test_idx]
    print(f"Train: {len(train_idx)} akun ({ytr.sum()} buzzer) | Test: {len(test_idx)} akun ({yte.sum()} buzzer)"
          + (" | split per group" if "group" in feat.columns else ""))

    print("\nPerbandingan model (data uji):")
    print(f"  {'model':22s} {'ROC-AUC':>8s} {'PR-AUC':>8s}")
    results = {}
    for name, model in candidates(args.seed).items():
        model.fit(Xtr, ytr)
        proba = model.predict_proba(Xte)[:, 1]
        results[name] = (model, proba, average_precision_score(yte, proba))
        print(f"  {name:22s} {roc_auc_score(yte, proba):8.3f} {results[name][2]:8.3f}")

    best_name = max(results, key=lambda k: results[k][2])
    best, proba, _ = results[best_name]
    print(f"\nModel terbaik (PR-AUC): {best_name}")

    # Ambang batas: F1 terbaik di data uji. Untuk produksi, tentukan dari
    # set validasi terpisah sesuai biaya salah tuduh vs. buzzer lolos.
    prec, rec, thr = precision_recall_curve(yte, proba)
    f1 = 2 * prec[:-1] * rec[:-1] / np.clip(prec[:-1] + rec[:-1], 1e-9, None)
    threshold = float(thr[np.argmax(f1)])
    pred = (proba >= threshold).astype(int)
    print(f"Ambang batas (F1 terbaik): {threshold:.2f}\n")
    print(classification_report(yte, pred, target_names=["real", "buzzer"], digits=3))
    tn, fp, fn, tp = confusion_matrix(yte, pred).ravel()
    print(f"Confusion matrix: real benar={tn}  real dituduh buzzer={fp}  buzzer lolos={fn}  buzzer tertangkap={tp}")

    imp = permutation_importance(best, Xte, yte, scoring="average_precision", n_repeats=5,
                                 random_state=args.seed, n_jobs=-1)
    importance = pd.Series(imp.importances_mean, index=FEATURE_COLUMNS).sort_values(ascending=False)
    print("\nFitur paling berpengaruh (permutation importance):")
    for f, v in importance.head(10).items():
        print(f"  {f:28s} {v:.4f}")

    # Latih ulang dengan semua data untuk model final.
    final = candidates(args.seed)[best_name].fit(X, y)
    real = X[y == 0]
    bundle = {
        "model": final,
        "model_name": best_name,
        "features": FEATURE_COLUMNS,
        "threshold": threshold,
        "importance": importance.to_dict(),
        # Statistik akun real, untuk menjelaskan kenapa sebuah akun dicurigai.
        "real_median": real.median().to_dict(),
        "real_iqr": (real.quantile(0.75) - real.quantile(0.25)).replace(0, 1e-6).to_dict(),
    }
    print("\nMelatih model satu-akun (untuk web) ...")
    bundle["solo"] = train_solo(feat, args.seed)
    bundle["data_kind"] = args.data_kind
    bundle["sklearn_version"] = sklearn.__version__
    save_bundle(bundle, args.model)
    print(f"\nModel tersimpan -> {args.model}")
    print(json.dumps({"model": best_name, "threshold": round(threshold, 3)}))


if __name__ == "__main__":
    main()
