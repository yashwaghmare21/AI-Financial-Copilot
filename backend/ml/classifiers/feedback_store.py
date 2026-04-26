"""
ml/classifiers/feedback_store.py — Persist user classification corrections.

When a user corrects a transaction's category, the (description, merchant,
correct_category) triple is appended to a JSONL feedback file.
These corrections are used in the next training cycle to improve accuracy.

Storage: ml/models_store/feedback.jsonl (one JSON object per line)

The feedback store is intentionally simple — it uses file-based storage
rather than a DB table to keep the ML layer decoupled from the app DB.
In production, replace with a proper DB table or message queue.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


FEEDBACK_PATH = os.path.join(
    os.path.dirname(__file__), "..", "models_store", "feedback.jsonl"
)


def record_feedback(
    description:      str,
    merchant:         Optional[str],
    predicted_category: str,
    correct_category: str,
    user_id:          Optional[int] = None,
) -> None:
    """
    Append one correction record to the feedback JSONL file.
    Thread-safe for single-process deployments (file append is atomic on Linux).
    """
    if predicted_category == correct_category:
        return   # no correction needed

    record = {
        "description":        description.strip()[:500],
        "merchant":           (merchant or "").strip()[:255],
        "predicted_category": predicted_category,
        "correct_category":   correct_category,
        "user_id":            user_id,
        "recorded_at":        datetime.now(timezone.utc).isoformat(),
    }

    os.makedirs(os.path.dirname(FEEDBACK_PATH), exist_ok=True)
    with open(FEEDBACK_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def load_feedback() -> list[dict]:
    """Load all feedback records. Returns empty list if file doesn't exist."""
    if not os.path.exists(FEEDBACK_PATH):
        return []
    records = []
    with open(FEEDBACK_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return records


def feedback_as_training_rows() -> list[tuple[str, str, str]]:
    """
    Return feedback records as (description, merchant, correct_category) triples.
    Ready to be appended to the training dataset CSV for retraining.
    """
    return [
        (r["description"], r["merchant"], r["correct_category"])
        for r in load_feedback()
    ]


def feedback_stats() -> dict:
    """Summary statistics about the collected feedback."""
    records = load_feedback()
    if not records:
        return {"total": 0, "corrections_by_category": {}}

    from collections import Counter
    by_cat = Counter(r["correct_category"] for r in records)
    return {
        "total":                    len(records),
        "corrections_by_category":  dict(by_cat.most_common()),
        "most_corrected_to":        by_cat.most_common(1)[0][0] if by_cat else None,
    }


def export_to_csv(output_path: str) -> int:
    """
    Export feedback records as a CSV suitable for training.
    Returns the number of rows written.
    """
    import csv
    records = load_feedback()
    if not records:
        return 0

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["description", "merchant", "category"])
        for r in records:
            writer.writerow([r["description"], r["merchant"], r["correct_category"]])

    return len(records)
