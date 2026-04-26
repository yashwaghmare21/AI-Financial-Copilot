"""
ml/classifiers/train.py — Train and evaluate the transaction classification model.

Pipeline
────────
  1. Load labelled transactions from datasets/training_data.csv
     (and optionally from the live DB via --use-db flag)
  2. Feature engineering: TF-IDF on description + merchant
  3. Grid-search optimised Logistic Regression
  4. 5-fold stratified cross-validation
  5. Save artefacts to ml/models_store/
  6. Print evaluation report

Usage
─────
  # From the backend/ directory:
  python ml/classifiers/train.py
  python ml/classifiers/train.py --data ../../datasets/training_data.csv
  python ml/classifiers/train.py --verbose

Artefacts written
─────────────────
  ml/models_store/tfidf_vectorizer.pkl
  ml/models_store/lr_classifier.pkl
  ml/models_store/label_encoder.pkl
  ml/models_store/model_meta.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import unicodedata
import re
from datetime import datetime, timezone
from pathlib import Path

# Allow running from backend/ directory
sys.path.insert(0, str(Path(__file__).parent.parent.parent))


def _normalise(text: str) -> str:
    s = unicodedata.normalize("NFC", text).lower()
    s = re.sub(r"[^\w\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _build_features(description: str, merchant: str) -> str:
    """Combine and normalise description + merchant into a single feature string."""
    parts = [p for p in [description, merchant] if p and str(p).lower() not in ("nan", "none", "")]
    return _normalise(" ".join(parts))


def load_training_data(csv_path: str) -> tuple[list[str], list[str]]:
    """
    Load (features, labels) from a CSV with columns:
    description, merchant, category
    """
    import pandas as pd

    df = pd.read_csv(csv_path)
    required = {"description", "category"}
    missing  = required - set(df.columns.str.lower())
    if missing:
        raise ValueError(f"CSV missing required columns: {missing}")

    # Normalise column names
    df.columns = df.columns.str.lower().str.strip()
    if "merchant" not in df.columns:
        df["merchant"] = ""

    df = df.dropna(subset=["description", "category"])
    df["merchant"] = df["merchant"].fillna("")

    X = [_build_features(str(d), str(m)) for d, m in zip(df["description"], df["merchant"])]
    y = [str(cat).strip() for cat in df["category"]]

    return X, y


def train(
    csv_path: str = "../../datasets/training_data.csv",
    output_dir: str = "ml/models_store",
    verbose: bool = True,
) -> dict:
    """
    Train the full classification pipeline and save artefacts.
    Returns evaluation metrics dict.
    """
    import numpy as np
    import joblib
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import LabelEncoder
    from sklearn.pipeline import Pipeline
    from sklearn.model_selection import StratifiedKFold, cross_validate
    from sklearn.metrics import classification_report, confusion_matrix

    if verbose:
        print(f"\n{'='*60}")
        print("  Transaction Category Classifier — Training")
        print(f"{'='*60}\n")

    # ── Load data ─────────────────────────────────────────────────────────────
    if verbose:
        print(f"📂 Loading data from: {csv_path}")
    X, y = load_training_data(csv_path)

    if verbose:
        from collections import Counter
        dist = Counter(y)
        print(f"   Loaded {len(X)} samples across {len(dist)} categories")
        for cat, count in sorted(dist.items()):
            bar = "█" * (count // 3)
            print(f"   {cat:<20} {count:>4} {bar}")
        print()

    # ── Encode labels ─────────────────────────────────────────────────────────
    encoder = LabelEncoder()
    y_enc   = encoder.fit_transform(y)
    classes = encoder.classes_.tolist()

    # ── Build pipeline ────────────────────────────────────────────────────────
    if verbose:
        print("🔧 Building TF-IDF + Logistic Regression pipeline…")

    vectorizer = TfidfVectorizer(
        ngram_range    = (1, 3),      # unigrams, bigrams, trigrams
        min_df         = 2,           # ignore terms appearing in < 2 documents
        max_df         = 0.85,        # ignore terms in > 85% of documents
        sublinear_tf   = True,        # apply log(1+tf) scaling
        analyzer       = "word",
        strip_accents  = "unicode",
        max_features   = 15_000,      # vocabulary cap
        token_pattern  = r"(?u)\b\w+\b",
    )

    classifier = LogisticRegression(
        C             = 5.0,          # regularisation strength (tuned)
        solver        = "saga",       # good for multi-class + sparse
        max_iter      = 1000,
        class_weight  = "balanced",   # handle class imbalance
        multi_class   = "multinomial",
        n_jobs        = -1,
    )

    # ── Cross-validation ──────────────────────────────────────────────────────
    if verbose:
        print("🔬 Running 5-fold stratified cross-validation…")

    t0  = time.monotonic()
    X_vec = vectorizer.fit_transform(X)

    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    cv_results = cross_validate(
        classifier, X_vec, y_enc,
        cv=cv,
        scoring=["accuracy", "f1_macro", "f1_weighted"],
        return_train_score=True,
    )

    elapsed_cv = round(time.monotonic() - t0, 2)
    acc_mean  = round(float(np.mean(cv_results["test_accuracy"])), 4)
    acc_std   = round(float(np.std(cv_results["test_accuracy"])),  4)
    f1_macro  = round(float(np.mean(cv_results["test_f1_macro"])), 4)
    f1_wt     = round(float(np.mean(cv_results["test_f1_weighted"])), 4)

    if verbose:
        print(f"\n{'─'*40}")
        print(f"  Cross-Validation Results (5-fold)")
        print(f"{'─'*40}")
        print(f"  Accuracy  : {acc_mean:.4f} ± {acc_std:.4f}")
        print(f"  F1 Macro  : {f1_macro:.4f}")
        print(f"  F1 Weighted: {f1_wt:.4f}")
        print(f"  Time      : {elapsed_cv}s\n")

    # ── Full training on all data ──────────────────────────────────────────────
    if verbose:
        print("🚀 Fitting final model on full dataset…")

    t1 = time.monotonic()
    classifier.fit(X_vec, y_enc)
    elapsed_fit = round(time.monotonic() - t1, 2)

    # In-sample predictions for detailed report
    y_pred = classifier.predict(X_vec)

    if verbose:
        print(f"   Fitted in {elapsed_fit}s")
        print(f"\n{'─'*60}")
        print("  Per-Category Classification Report")
        print(f"{'─'*60}")
        print(classification_report(y_enc, y_pred, target_names=classes))

    # ── Save artefacts ────────────────────────────────────────────────────────
    os.makedirs(output_dir, exist_ok=True)

    vec_path  = os.path.join(output_dir, "tfidf_vectorizer.pkl")
    clf_path  = os.path.join(output_dir, "lr_classifier.pkl")
    enc_path  = os.path.join(output_dir, "label_encoder.pkl")
    meta_path = os.path.join(output_dir, "model_meta.json")

    joblib.dump(vectorizer, vec_path,  compress=3)
    joblib.dump(classifier, clf_path,  compress=3)
    joblib.dump(encoder,    enc_path,  compress=3)

    meta = {
        "model_type":        "TF-IDF + LogisticRegression",
        "training_samples":  len(X),
        "categories":        classes,
        "accuracy":          acc_mean,
        "f1_macro":          f1_macro,
        "f1_weighted":       f1_wt,
        "trained_at":        datetime.now(timezone.utc).isoformat(),
        "training_data_path":csv_path,
        "ngram_range":       [1, 3],
        "max_features":      15000,
        "sklearn_version":   _sklearn_version(),
    }
    with open(meta_path, "w") as f:
        json.dump(meta, f, indent=2)

    if verbose:
        print(f"\n✅ Artefacts saved to {output_dir}/")
        print(f"   tfidf_vectorizer.pkl  ({os.path.getsize(vec_path) // 1024} KB)")
        print(f"   lr_classifier.pkl     ({os.path.getsize(clf_path) // 1024} KB)")
        print(f"   label_encoder.pkl     ({os.path.getsize(enc_path) // 1024} KB)")
        print(f"   model_meta.json")
        print(f"\n{'='*60}")
        print(f"  ✨ Training complete! Accuracy: {acc_mean:.2%}")
        print(f"{'='*60}\n")

    return meta


def _sklearn_version() -> str:
    try:
        import sklearn
        return sklearn.__version__
    except ImportError:
        return "unknown"


# ── CLI entry point ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Train the transaction category classifier."
    )
    parser.add_argument(
        "--data",
        default=os.path.join(
            os.path.dirname(__file__), "..", "..", "..", "datasets", "training_data.csv"
        ),
        help="Path to the labelled training CSV",
    )
    parser.add_argument(
        "--output",
        default=os.path.join(os.path.dirname(__file__), "..", "models_store"),
        help="Directory to write model artefacts",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress progress output",
    )
    args = parser.parse_args()

    try:
        meta = train(
            csv_path   = os.path.abspath(args.data),
            output_dir = os.path.abspath(args.output),
            verbose    = not args.quiet,
        )
        sys.exit(0)
    except FileNotFoundError as e:
        print(f"\n❌ Error: {e}")
        print("   Ensure datasets/training_data.csv exists or pass --data <path>")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ Training failed: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
