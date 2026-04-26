"""
api/routes/classify.py — Transaction classification API.

Routes
──────
POST /api/classify/single          Classify one transaction description
POST /api/classify/batch           Classify multiple descriptions at once
POST /api/classify/feedback        Submit a correction for a misclassified transaction
GET  /api/classify/info            Classifier metadata (accuracy, model type, etc.)
GET  /api/classify/categories      List all supported categories with descriptions
POST /api/classify/retrain         [Admin] Trigger model retraining (async)
GET  /api/classify/feedback/stats  [Admin] Feedback collection statistics
"""
from __future__ import annotations
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel, Field

from api.middleware.auth import get_admin_user, get_current_user
from models.user import User
from models.transaction import Category, ClassificationMethod
from services.classifier import (
    classify_transaction,
    classify_transaction_full,
    classify_batch,
    get_classifier_stats,
    _ml_clf,
)
from ml.classifiers.feedback_store import (
    record_feedback, feedback_stats, feedback_as_training_rows,
)

router = APIRouter(prefix="/api/classify", tags=["Classification"])


# ── Request / response schemas ────────────────────────────────────────────────

class ClassifyRequest(BaseModel):
    description: str = Field(min_length=1, max_length=500)
    merchant:    Optional[str] = Field(default=None, max_length=255)


class ClassifyResponse(BaseModel):
    category:     str
    confidence:   float
    method:       str
    ml_available: bool
    alternatives: list[dict] = []


class BatchClassifyItem(BaseModel):
    description: str = Field(min_length=1, max_length=500)
    merchant:    Optional[str] = Field(default=None, max_length=255)
    id:          Optional[str] = None   # caller-supplied id echoed back


class BatchClassifyResponse(BaseModel):
    results: list[dict]
    total:   int
    ml_used: int
    rule_used: int


class FeedbackRequest(BaseModel):
    description:         str
    merchant:            Optional[str] = None
    predicted_category:  str
    correct_category:    str = Field(
        description="The correct category from the allowed list"
    )
    transaction_id:      Optional[int] = None


class FeedbackResponse(BaseModel):
    recorded: bool
    message:  str


class CategoryInfo(BaseModel):
    value:       str
    label:       str
    description: str
    examples:    list[str]


# ── Category metadata ─────────────────────────────────────────────────────────

CATEGORY_META: dict[str, dict] = {
    "Food": {
        "label":       "Food & Dining",
        "description": "Restaurants, food delivery, groceries, and beverages.",
        "examples":    ["Zomato Order", "Swiggy Delivery", "Starbucks Coffee", "BigBasket Grocery"],
    },
    "Shopping": {
        "label":       "Shopping",
        "description": "Online and offline retail purchases, clothing, electronics.",
        "examples":    ["Amazon Purchase", "Flipkart Order", "Myntra Fashion", "D-Mart"],
    },
    "Travel": {
        "label":       "Travel & Transport",
        "description": "Cab rides, flights, trains, petrol, and hotel stays.",
        "examples":    ["Uber Ride", "IRCTC Ticket", "IndiGo Flight", "BPCL Petrol"],
    },
    "Bills": {
        "label":       "Bills & Utilities",
        "description": "Electricity, internet, phone bills, rent, and insurance premiums.",
        "examples":    ["MSEDCL Electricity", "Airtel Bill", "Jio Recharge", "House Rent"],
    },
    "Entertainment": {
        "label":       "Entertainment",
        "description": "Movies, OTT streaming, music, games, and events.",
        "examples":    ["Netflix", "BookMyShow Movie", "Steam Game", "PVR Cinemas"],
    },
    "Subscriptions": {
        "label":       "Subscriptions",
        "description": "Recurring monthly or annual memberships and software plans.",
        "examples":    ["Adobe Creative Cloud", "LinkedIn Premium", "NordVPN", "GitHub Pro"],
    },
    "Health": {
        "label":       "Health & Wellness",
        "description": "Medicines, doctor visits, gym memberships, and diagnostics.",
        "examples":    ["Apollo Pharmacy", "Doctor Consultation", "Cult.fit Gym", "Lab Test"],
    },
    "Education": {
        "label":       "Education",
        "description": "Courses, tuition fees, coaching, and books.",
        "examples":    ["Udemy Course", "College Fee", "Unacademy", "Coaching Institute"],
    },
    "Transfers": {
        "label":       "Transfers & Investments",
        "description": "UPI transfers, bank transfers, salary, dividends, and investments.",
        "examples":    ["UPI to Friend", "NEFT Transfer", "Zerodha Trade", "SIP Investment"],
    },
    "Other": {
        "label":       "Other",
        "description": "Transactions that don't match any known category.",
        "examples":    ["Miscellaneous Payment", "Unknown Merchant"],
    },
}


# ── Background retraining ─────────────────────────────────────────────────────

def _retrain_background(include_feedback: bool) -> None:
    """Run in a background thread — does not block the HTTP response."""
    import os
    import tempfile
    import pandas as pd
    from ml.classifiers.train import train

    base_csv = os.path.join(
        os.path.dirname(__file__), "..", "..", "..", "datasets", "training_data.csv"
    )
    output_dir = os.path.join(
        os.path.dirname(__file__), "..", "..", "ml", "models_store"
    )

    if include_feedback:
        rows = feedback_as_training_rows()
        if rows:
            base_df = pd.read_csv(base_csv)
            fb_df   = pd.DataFrame(rows, columns=["description", "merchant", "category"])
            combined = pd.concat([base_df, fb_df], ignore_index=True)
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".csv", delete=False, prefix="combined_"
            ) as tmp:
                combined.to_csv(tmp.name, index=False)
                data_path = tmp.name
        else:
            data_path = base_csv
    else:
        data_path = base_csv

    try:
        train(csv_path=data_path, output_dir=output_dir, verbose=False)
        # Reload the ML classifier singleton
        _ml_clf._load_attempted = False
        _ml_clf._model          = None
        _ml_clf._vectorizer     = None
        _ml_clf._encoder        = None
    except Exception as e:
        # Retraining errors are non-fatal — log and move on
        import logging
        logging.getLogger(__name__).error(f"Retraining failed: {e}")


# ── Routes ────────────────────────────────────────────────────────────────────

@router.post("/single", response_model=ClassifyResponse)
async def classify_single(
    payload:      ClassifyRequest,
    current_user: User = Depends(get_current_user),
):
    """
    Classify a single transaction description.

    Returns the predicted category, confidence score (0–1), and the
    classification method used (rule_based | ml_model).
    Also returns up to 2 alternative categories for the frontend to offer
    a correction selector.
    """
    result = classify_transaction_full(payload.description, payload.merchant)
    return ClassifyResponse(**result)


@router.post("/batch", response_model=BatchClassifyResponse)
async def classify_batch_endpoint(
    items:        list[BatchClassifyItem],
    current_user: User = Depends(get_current_user),
):
    """
    Classify multiple transactions in a single request.

    Up to 500 items per call. Uses batch vectorisation for ~10x speedup
    over calling /single in a loop.
    """
    if len(items) > 500:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Batch limit is 500 items per request.",
        )

    pairs   = [(item.description, item.merchant) for item in items]
    results = classify_batch(pairs)

    ml_used   = sum(1 for _, _, m in results if m == ClassificationMethod.ML_MODEL.value)
    rule_used = len(results) - ml_used

    output = []
    for item, (cat, conf, method) in zip(items, results):
        entry = {
            "category":   cat.value,
            "confidence": conf,
            "method":     method,
        }
        if item.id is not None:
            entry["id"] = item.id
        output.append(entry)

    return BatchClassifyResponse(
        results   = output,
        total     = len(output),
        ml_used   = ml_used,
        rule_used = rule_used,
    )


@router.post("/feedback", response_model=FeedbackResponse)
async def submit_feedback(
    payload:      FeedbackRequest,
    current_user: User = Depends(get_current_user),
):
    """
    Submit a correction when the auto-classification was wrong.

    Corrections are stored in ml/models_store/feedback.jsonl and are
    incorporated into the next model retraining cycle.
    """
    # Validate the correct category
    try:
        Category(payload.correct_category)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid category: {payload.correct_category!r}. "
                   f"Allowed: {[c.value for c in Category]}",
        )

    record_feedback(
        description         = payload.description,
        merchant            = payload.merchant,
        predicted_category  = payload.predicted_category,
        correct_category    = payload.correct_category,
        user_id             = current_user.id,
    )

    return FeedbackResponse(
        recorded = True,
        message  = "Thank you! Your correction has been recorded and will improve future classifications.",
    )


@router.get("/info")
async def classifier_info(
    current_user: User = Depends(get_current_user),
):
    """
    Return metadata about the current classification system.
    Includes ML model accuracy, training date, and rule counts.
    """
    return get_classifier_stats()


@router.get("/categories", response_model=list[CategoryInfo])
async def list_categories(
    current_user: User = Depends(get_current_user),
):
    """List all supported spending categories with descriptions and examples."""
    return [
        CategoryInfo(
            value       = cat.value,
            label       = CATEGORY_META[cat.value]["label"],
            description = CATEGORY_META[cat.value]["description"],
            examples    = CATEGORY_META[cat.value]["examples"],
        )
        for cat in Category
        if cat.value in CATEGORY_META
    ]


@router.post("/retrain", tags=["Admin"])
async def trigger_retrain(
    background_tasks: BackgroundTasks,
    include_feedback: bool = True,
    _admin: User = Depends(get_admin_user),
):
    """
    [Admin only] Trigger a model retraining job in the background.

    The endpoint returns immediately. Retraining runs asynchronously
    and typically takes 10–30 seconds depending on dataset size.
    Set include_feedback=true to incorporate user corrections.
    """
    background_tasks.add_task(_retrain_background, include_feedback)
    return {
        "status":          "retraining_started",
        "include_feedback": include_feedback,
        "message":         "Retraining job started in background. Check /api/classify/info in ~30s.",
    }


@router.get("/feedback/stats", tags=["Admin"])
async def get_feedback_stats(
    _admin: User = Depends(get_admin_user),
):
    """[Admin only] Statistics about collected user feedback corrections."""
    return feedback_stats()
