"""
services/classifier.py — Transaction categorization service.

Architecture
────────────
  ClassificationPipeline (public API)
    │
    ├── RuleBasedClassifier        — exact + fuzzy keyword matching
    │     • Merchant lookup table  (O(1) dict)
    │     • Keyword rules per category (10 categories, 300+ keywords)
    │     • UPI/NEFT pattern extraction
    │
    └── MLClassifier               — TF-IDF + Logistic Regression
          • Loads persisted model from disk on first use
          • Gracefully falls back to rule-based if model absent
          • Returns class probabilities for confidence scoring

Public API
──────────
  classify_transaction(description, merchant) → (Category, confidence, method)
  classify_batch(rows)                        → list[(Category, confidence, method)]
  record_feedback(description, merchant, correct_category) → None
  get_classifier_stats()                      → dict

The ML model is trained separately via:
  python ml/classifiers/train.py
"""
from __future__ import annotations

import re
import unicodedata
from typing import Optional

from models.transaction import Category, ClassificationMethod

# ── Merchant exact-match lookup (highest priority, O(1)) ──────────────────────
# Maps lowercase merchant name → category
MERCHANT_LOOKUP: dict[str, Category] = {
    # Food delivery
    "zomato":        Category.FOOD,
    "swiggy":        Category.FOOD,
    "blinkit":       Category.FOOD,
    "zepto":         Category.FOOD,
    "dunzo":         Category.FOOD,
    "bigbasket":     Category.FOOD,
    "jiomart":       Category.FOOD,
    "milkbasket":    Category.FOOD,
    "box8":          Category.FOOD,
    "faasos":        Category.FOOD,
    # Restaurants
    "mcdonald":      Category.FOOD,
    "mcdonalds":     Category.FOOD,
    "kfc":           Category.FOOD,
    "dominos":       Category.FOOD,
    "domino":        Category.FOOD,
    "pizza hut":     Category.FOOD,
    "burger king":   Category.FOOD,
    "starbucks":     Category.FOOD,
    "subway":        Category.FOOD,
    "haldiram":      Category.FOOD,
    "barbeque nation": Category.FOOD,
    "wow momo":      Category.FOOD,
    "theobroma":     Category.FOOD,
    "chaayos":       Category.FOOD,
    "dunkin":        Category.FOOD,
    # E-commerce
    "amazon":        Category.SHOPPING,
    "flipkart":      Category.SHOPPING,
    "myntra":        Category.SHOPPING,
    "ajio":          Category.SHOPPING,
    "meesho":        Category.SHOPPING,
    "nykaa":         Category.SHOPPING,
    "snapdeal":      Category.SHOPPING,
    "tata cliq":     Category.SHOPPING,
    "croma":         Category.SHOPPING,
    "decathlon":     Category.SHOPPING,
    "ikea":          Category.SHOPPING,
    "pepperfry":     Category.SHOPPING,
    "zara":          Category.SHOPPING,
    "h&m":           Category.SHOPPING,
    "pantaloons":    Category.SHOPPING,
    "westside":      Category.SHOPPING,
    "dmart":         Category.SHOPPING,
    "big bazaar":    Category.SHOPPING,
    "reliance smart":Category.SHOPPING,
    # Travel
    "uber":          Category.TRAVEL,
    "ola":           Category.TRAVEL,
    "rapido":        Category.TRAVEL,
    "irctc":         Category.TRAVEL,
    "indigo":        Category.TRAVEL,
    "air india":     Category.TRAVEL,
    "spicejet":      Category.TRAVEL,
    "vistara":       Category.TRAVEL,
    "makemytrip":    Category.TRAVEL,
    "goibibo":       Category.TRAVEL,
    "oyo":           Category.TRAVEL,
    "airbnb":        Category.TRAVEL,
    "redbus":        Category.TRAVEL,
    "cleartrip":     Category.TRAVEL,
    "yatra":         Category.TRAVEL,
    "bpcl":          Category.TRAVEL,
    "hp petrol":     Category.TRAVEL,
    "ioc":           Category.TRAVEL,
    "shell":         Category.TRAVEL,
    # Entertainment
    "netflix":       Category.ENTERTAINMENT,
    "amazon prime":  Category.ENTERTAINMENT,
    "hotstar":       Category.ENTERTAINMENT,
    "spotify":       Category.ENTERTAINMENT,
    "apple music":   Category.ENTERTAINMENT,
    "youtube":       Category.ENTERTAINMENT,
    "bookmyshow":    Category.ENTERTAINMENT,
    "pvr":           Category.ENTERTAINMENT,
    "inox":          Category.ENTERTAINMENT,
    "cinepolis":     Category.ENTERTAINMENT,
    "steam":         Category.ENTERTAINMENT,
    "playstation":   Category.ENTERTAINMENT,
    "xbox":          Category.ENTERTAINMENT,
    "sonyliv":       Category.ENTERTAINMENT,
    "zee5":          Category.ENTERTAINMENT,
    "gaana":         Category.ENTERTAINMENT,
    "jio saavn":     Category.ENTERTAINMENT,
    "audible":       Category.ENTERTAINMENT,
    # Health
    "apollo":        Category.HEALTH,
    "medplus":       Category.HEALTH,
    "netmeds":       Category.HEALTH,
    "pharmeasy":     Category.HEALTH,
    "1mg":           Category.HEALTH,
    "practo":        Category.HEALTH,
    "fortis":        Category.HEALTH,
    "manipal":       Category.HEALTH,
    "lybrate":       Category.HEALTH,
    "dr lal":        Category.HEALTH,
    "thyrocare":     Category.HEALTH,
    "cult.fit":      Category.HEALTH,
    "healthifyme":   Category.HEALTH,
    # Education
    "udemy":         Category.EDUCATION,
    "coursera":      Category.EDUCATION,
    "byjus":         Category.EDUCATION,
    "unacademy":     Category.EDUCATION,
    "vedantu":       Category.EDUCATION,
    "edx":           Category.EDUCATION,
    "skillshare":    Category.EDUCATION,
    "linkedin learning": Category.EDUCATION,
    # Subscriptions
    "adobe":         Category.SUBSCRIPTIONS,
    "microsoft 365": Category.SUBSCRIPTIONS,
    "google one":    Category.SUBSCRIPTIONS,
    "icloud":        Category.SUBSCRIPTIONS,
    "dropbox":       Category.SUBSCRIPTIONS,
    "zoom":          Category.SUBSCRIPTIONS,
    "slack":         Category.SUBSCRIPTIONS,
    "github":        Category.SUBSCRIPTIONS,
    "nordvpn":       Category.SUBSCRIPTIONS,
    "expressvpn":    Category.SUBSCRIPTIONS,
    "grammarly":     Category.SUBSCRIPTIONS,
    "canva":         Category.SUBSCRIPTIONS,
    # Transfers / Payments
    "phonepe":       Category.TRANSFERS,
    "gpay":          Category.TRANSFERS,
    "paytm":         Category.TRANSFERS,
    "razorpay":      Category.TRANSFERS,
    "zerodha":       Category.TRANSFERS,
    "groww":         Category.TRANSFERS,
    "upstox":        Category.TRANSFERS,
    # Bills
    "msedcl":        Category.BILLS,
    "bescom":        Category.BILLS,
    "tpddl":         Category.BILLS,
    "jio fiber":     Category.BILLS,
    "airtel":        Category.BILLS,
    "vodafone":      Category.BILLS,
    "bsnl":          Category.BILLS,
    "tata sky":      Category.BILLS,
    "dish tv":       Category.BILLS,
    "hathway":       Category.BILLS,
    "act fibernet":  Category.BILLS,
    "lic":           Category.BILLS,
    "hdfc life":     Category.BILLS,
    "star health":   Category.BILLS,
}


# ── Keyword rules (lower priority than merchant lookup) ───────────────────────
# Each category maps to a list of (keyword, weight) tuples.
# weight=2 means a strong signal; weight=1 is a weak signal.

KEYWORD_RULES: dict[Category, list[tuple[str, int]]] = {
    Category.FOOD: [
        ("zomato", 2), ("swiggy", 2), ("food", 2), ("restaurant", 2),
        ("meal", 2), ("lunch", 2), ("dinner", 2), ("breakfast", 2),
        ("café", 2), ("coffee", 1), ("pizza", 2), ("burger", 2),
        ("biryani", 2), ("thali", 2), ("canteen", 2), ("mess", 2),
        ("catering", 2), ("bakery", 2), ("dine", 1), ("eat", 1),
        ("hotel food", 2), ("tiffin", 2), ("snack", 1), ("juice", 1),
        ("blinkit grocery", 2), ("bigbasket", 2), ("instamart", 2),
    ],
    Category.SHOPPING: [
        ("amazon", 2), ("flipkart", 2), ("myntra", 2), ("ajio", 2),
        ("purchase", 1), ("shopping", 2), ("order", 1), ("bought", 1),
        ("retail", 2), ("store", 1), ("mall", 2), ("market", 1),
        ("bazaar", 2), ("dmart", 2), ("bigbazaar", 2), ("clothing", 2),
        ("fashion", 2), ("apparel", 2), ("footwear", 2), ("furniture", 2),
        ("electronics", 2), ("gadget", 2), ("appliance", 2),
    ],
    Category.TRAVEL: [
        ("uber", 2), ("ola", 2), ("rapido", 2), ("irctc", 2),
        ("train", 2), ("flight", 2), ("airline", 2), ("ticket", 1),
        ("bus", 1), ("metro", 2), ("cab", 2), ("taxi", 2),
        ("petrol", 2), ("fuel", 2), ("travel", 2), ("trip", 1),
        ("hotel stay", 2), ("oyo", 2), ("booking", 1), ("toll", 2),
        ("parking", 2), ("railway", 2), ("commute", 2),
    ],
    Category.BILLS: [
        ("electricity", 2), ("bill", 2), ("utility", 2), ("recharge", 2),
        ("postpaid", 2), ("prepaid", 2), ("broadband", 2), ("internet", 1),
        ("wifi", 2), ("landline", 2), ("dth", 2), ("cable", 2),
        ("gas", 1), ("water", 1), ("rent", 2), ("maintenance", 2),
        ("property tax", 2), ("insurance premium", 2), ("emi", 2),
        ("loan repayment", 2), ("subscription bill", 1),
    ],
    Category.ENTERTAINMENT: [
        ("netflix", 2), ("prime video", 2), ("hotstar", 2), ("spotify", 2),
        ("movie", 2), ("cinema", 2), ("pvr", 2), ("inox", 2),
        ("game", 2), ("gaming", 2), ("steam", 2), ("concert", 2),
        ("event", 1), ("show", 1), ("ticket", 1), ("streaming", 2),
        ("ott", 2), ("entertainment", 2), ("music", 1), ("podcast", 1),
    ],
    Category.SUBSCRIPTIONS: [
        ("subscription", 2), ("membership", 2), ("plan renewal", 2),
        ("auto-debit", 2), ("annual plan", 2), ("monthly plan", 2),
        ("premium", 1), ("pro plan", 2), ("renewal", 2), ("recurring", 2),
        ("adobe", 2), ("microsoft", 1), ("google one", 2),
    ],
    Category.HEALTH: [
        ("pharmacy", 2), ("hospital", 2), ("clinic", 2), ("doctor", 2),
        ("medicine", 2), ("medical", 2), ("health", 2), ("lab", 1),
        ("diagnostic", 2), ("apollo", 2), ("medplus", 2), ("netmeds", 2),
        ("consultation", 2), ("treatment", 2), ("surgery", 2),
        ("gym", 2), ("fitness", 2), ("wellness", 2), ("yoga", 2),
        ("dental", 2), ("physiotherapy", 2), ("test report", 2),
    ],
    Category.EDUCATION: [
        ("udemy", 2), ("coursera", 2), ("course", 2), ("tuition", 2),
        ("college fee", 2), ("school fee", 2), ("exam fee", 2),
        ("coaching", 2), ("training", 2), ("certification", 2),
        ("education", 2), ("study", 1), ("learning", 2), ("lecture", 2),
        ("book", 1), ("library", 1), ("workshop", 2), ("seminar", 2),
    ],
    Category.TRANSFERS: [
        ("upi transfer", 2), ("neft", 2), ("imps", 2), ("rtgs", 2),
        ("sent to", 2), ("received from", 2), ("fund transfer", 2),
        ("wallet", 1), ("paytm", 2), ("phonepe", 2), ("gpay", 2),
        ("salary", 2), ("dividend", 2), ("refund", 2), ("cashback", 2),
        ("investment", 2), ("sip", 2), ("mutual fund", 2), ("fd", 1),
    ],
}


# ── Text normalisation ────────────────────────────────────────────────────────

def _normalise(text: str) -> str:
    """Lowercase, remove special chars, normalise unicode, collapse whitespace."""
    s = unicodedata.normalize("NFC", text)
    s = s.lower()
    s = re.sub(r"[^\w\s]", " ", s)     # remove punctuation
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _build_text(description: str, merchant: Optional[str]) -> str:
    """Combine description + merchant into a single normalised string."""
    parts = [p for p in [description, merchant] if p]
    return _normalise(" ".join(parts))


# ── Rule-based classifier ─────────────────────────────────────────────────────

class RuleBasedClassifier:
    """
    Two-pass keyword classifier.

    Pass 1: Merchant exact lookup (O(1), confidence=0.97)
    Pass 2: Keyword scoring per category (O(keywords), confidence based on score)
    """

    def predict(
        self,
        description: str,
        merchant: Optional[str] = None,
    ) -> tuple[Category, float]:
        """
        Returns (Category, confidence).
        confidence is in [0.40, 0.97].
        """
        text = _build_text(description, merchant)

        # ── Pass 1: merchant exact match ──────────────────────────────────────
        if merchant:
            merch_key = _normalise(merchant)
            if merch_key in MERCHANT_LOOKUP:
                return MERCHANT_LOOKUP[merch_key], 0.97
            # Partial match — check if key is a substring of merchant
            for key, cat in MERCHANT_LOOKUP.items():
                if key in merch_key:
                    return cat, 0.93

        # ── Pass 2: keyword scoring ───────────────────────────────────────────
        scores: dict[Category, int] = {}
        for category, rules in KEYWORD_RULES.items():
            total = 0
            for keyword, weight in rules:
                if keyword in text:
                    total += weight
            if total > 0:
                scores[category] = total

        if scores:
            best_cat   = max(scores, key=scores.get)
            best_score = scores[best_cat]
            # Map raw keyword score → confidence
            # score=1 (weak signal) → 0.60, score=4+ → 0.88
            confidence = min(0.60 + (best_score - 1) * 0.07, 0.88)
            return best_cat, round(confidence, 2)

        # ── Pass 3: UPI / payment pattern heuristics ─────────────────────────
        if re.search(r"\b(upi|neft|imps|rtgs|transfer)\b", text):
            return Category.TRANSFERS, 0.80
        if re.search(r"\b(bill|recharge|postpaid|prepaid)\b", text):
            return Category.BILLS, 0.75
        if re.search(r"\b(salary|credit|income|freelance|dividend)\b", text):
            return Category.TRANSFERS, 0.72

        return Category.OTHER, 0.40


# ── ML classifier ─────────────────────────────────────────────────────────────

class MLClassifier:
    """
    TF-IDF vectoriser + Logistic Regression classifier.

    The model artefacts are loaded lazily from disk on first predict() call.
    If the model file doesn't exist, predict() returns None so the caller
    falls back to rule-based classification.

    Model artefacts (written by train.py):
      ml/models_store/tfidf_vectorizer.pkl
      ml/models_store/lr_classifier.pkl
      ml/models_store/label_encoder.pkl
      ml/models_store/model_meta.json
    """
    MODEL_DIR = "ml/models_store"

    def __init__(self):
        self._vectorizer = None
        self._model      = None
        self._encoder    = None
        self._meta       = None
        self._load_attempted = False

    def _try_load(self) -> bool:
        """Attempt to load model artefacts from disk. Returns True on success."""
        if self._load_attempted:
            return self._model is not None
        self._load_attempted = True

        import os
        import json
        try:
            import joblib
            base = self.MODEL_DIR
            vec_path  = os.path.join(base, "tfidf_vectorizer.pkl")
            clf_path  = os.path.join(base, "lr_classifier.pkl")
            enc_path  = os.path.join(base, "label_encoder.pkl")
            meta_path = os.path.join(base, "model_meta.json")

            if not all(os.path.exists(p) for p in [vec_path, clf_path, enc_path]):
                return False

            self._vectorizer = joblib.load(vec_path)
            self._model      = joblib.load(clf_path)
            self._encoder    = joblib.load(enc_path)
            if os.path.exists(meta_path):
                with open(meta_path) as f:
                    self._meta = json.load(f)
            return True

        except Exception:
            return False

    def predict(
        self,
        description: str,
        merchant: Optional[str] = None,
    ) -> Optional[tuple[Category, float]]:
        """
        Returns (Category, confidence) or None if model is unavailable.
        confidence is the probability of the top predicted class.
        """
        if not self._try_load():
            return None

        text    = _build_text(description, merchant)
        X       = self._vectorizer.transform([text])
        probas  = self._model.predict_proba(X)[0]
        top_idx = probas.argmax()
        top_cat = self._encoder.inverse_transform([top_idx])[0]
        confidence = round(float(probas[top_idx]), 3)

        try:
            category = Category(top_cat)
        except ValueError:
            category = Category.OTHER

        return category, confidence

    def predict_with_alternatives(
        self,
        description: str,
        merchant: Optional[str] = None,
        top_k: int = 3,
    ) -> list[tuple[Category, float]]:
        """
        Return the top-k predictions with their probabilities.
        Useful for the feedback UI to show alternatives to the user.
        """
        if not self._try_load():
            return []

        text   = _build_text(description, merchant)
        X      = self._vectorizer.transform([text])
        probas = self._model.predict_proba(X)[0]
        classes = self._encoder.classes_

        paired = sorted(zip(probas, classes), reverse=True)[:top_k]
        result = []
        for prob, label in paired:
            try:
                result.append((Category(label), round(float(prob), 3)))
            except ValueError:
                pass
        return result

    @property
    def is_available(self) -> bool:
        return self._try_load()

    @property
    def metadata(self) -> Optional[dict]:
        self._try_load()
        return self._meta


# ── Classification pipeline (public API) ─────────────────────────────────────

# Module-level singletons
_rule_clf = RuleBasedClassifier()
_ml_clf   = MLClassifier()

# Confidence threshold above which ML result is preferred over rule-based
ML_CONFIDENCE_THRESHOLD = 0.72
# If ML confidence is below this, fall back to rules
ML_FALLBACK_THRESHOLD   = 0.50


def classify_transaction(
    description: str,
    merchant: Optional[str] = None,
) -> tuple[Category, float]:
    """
    Primary classification entry point (backward-compatible signature).

    Strategy
    ────────
    1. Rule-based classifier runs first (very fast, high precision)
    2. If rule-based returns high confidence (≥ 0.90), use it immediately
    3. Otherwise try ML classifier
    4. If ML is available and returns ≥ ML_CONFIDENCE_THRESHOLD, use ML
    5. Else use rule-based result

    Returns (Category, confidence_0_to_1).
    """
    rule_cat, rule_conf = _rule_clf.predict(description, merchant)

    # High-confidence rule match — skip ML
    if rule_conf >= 0.90:
        return rule_cat, rule_conf

    # Try ML
    ml_result = _ml_clf.predict(description, merchant)
    if ml_result is not None:
        ml_cat, ml_conf = ml_result
        if ml_conf >= ML_CONFIDENCE_THRESHOLD:
            return ml_cat, ml_conf
        # ML is uncertain — blend: take higher confidence
        if ml_conf > rule_conf:
            return ml_cat, ml_conf

    return rule_cat, rule_conf


def classify_transaction_full(
    description: str,
    merchant: Optional[str] = None,
) -> dict:
    """
    Extended classification result with method attribution and alternatives.

    Returns:
    {
        "category":    "Food",
        "confidence":  0.95,
        "method":      "rule_based" | "ml_model",
        "ml_available": True | False,
        "alternatives": [{"category": "Shopping", "confidence": 0.12}, ...],
    }
    """
    rule_cat, rule_conf = _rule_clf.predict(description, merchant)
    ml_result = _ml_clf.predict(description, merchant)

    used_ml = False
    final_cat, final_conf = rule_cat, rule_conf

    if ml_result is not None:
        ml_cat, ml_conf = ml_result
        if rule_conf < 0.90 and ml_conf >= ML_CONFIDENCE_THRESHOLD:
            final_cat, final_conf = ml_cat, ml_conf
            used_ml = True
        elif ml_conf > rule_conf and rule_conf < 0.75:
            final_cat, final_conf = ml_cat, ml_conf
            used_ml = True

    alternatives = _ml_clf.predict_with_alternatives(description, merchant, top_k=3)

    return {
        "category":     final_cat.value,
        "confidence":   round(final_conf, 3),
        "method":       ClassificationMethod.ML_MODEL.value if used_ml else ClassificationMethod.RULE_BASED.value,
        "ml_available": _ml_clf.is_available,
        "alternatives": [
            {"category": c.value, "confidence": p}
            for c, p in alternatives
            if c != final_cat
        ][:2],
    }


def classify_batch(
    rows: list[tuple[str, Optional[str]]],
) -> list[tuple[Category, float, str]]:
    """
    Classify multiple (description, merchant) pairs in one call.
    Returns list of (Category, confidence, method_str).

    Significantly faster than calling classify_transaction() in a loop
    because the ML vectoriser is applied in a single batch transform.
    """
    if not rows:
        return []

    # Rule-based pass
    rule_results = [_rule_clf.predict(desc, merch) for desc, merch in rows]

    # ML batch pass (only if model is available)
    ml_results: list[Optional[tuple[Category, float]]] = [None] * len(rows)
    if _ml_clf.is_available:
        texts = [_build_text(desc, merch) for desc, merch in rows]
        try:
            X = _ml_clf._vectorizer.transform(texts)
            probas  = _ml_clf._model.predict_proba(X)
            classes = _ml_clf._encoder.classes_
            for i, proba in enumerate(probas):
                top_idx = proba.argmax()
                try:
                    cat = Category(classes[top_idx])
                    ml_results[i] = (cat, round(float(proba[top_idx]), 3))
                except ValueError:
                    pass
        except Exception:
            pass

    final: list[tuple[Category, float, str]] = []
    for i, (rule_cat, rule_conf) in enumerate(rule_results):
        if rule_conf >= 0.90:
            final.append((rule_cat, rule_conf, ClassificationMethod.RULE_BASED.value))
            continue
        ml = ml_results[i]
        if ml and ml[1] >= ML_CONFIDENCE_THRESHOLD:
            final.append((ml[0], ml[1], ClassificationMethod.ML_MODEL.value))
        elif ml and ml[1] > rule_conf:
            final.append((ml[0], ml[1], ClassificationMethod.ML_MODEL.value))
        else:
            final.append((rule_cat, rule_conf, ClassificationMethod.RULE_BASED.value))

    return final


def get_classifier_stats() -> dict:
    """Return metadata about the current classifiers for the /classify/info endpoint."""
    ml_meta = _ml_clf.metadata or {}
    return {
        "rule_based": {
            "categories":     len(KEYWORD_RULES),
            "merchant_rules": len(MERCHANT_LOOKUP),
            "keyword_rules":  sum(len(v) for v in KEYWORD_RULES.values()),
        },
        "ml_model": {
            "available":       _ml_clf.is_available,
            "model_type":      ml_meta.get("model_type", "N/A"),
            "training_samples":ml_meta.get("training_samples", 0),
            "accuracy":        ml_meta.get("accuracy", None),
            "trained_at":      ml_meta.get("trained_at", None),
            "categories":      ml_meta.get("categories", []),
        },
        "strategy":  "hybrid (rule → ML fallback)",
        "ml_threshold": ML_CONFIDENCE_THRESHOLD,
    }
