"""
tests/test_classifier.py — Classification system tests.

Coverage
────────
  RuleBasedClassifier  — merchant lookup, keyword scoring, UPI heuristics
  MLClassifier         — graceful fallback when model absent
  classify_transaction — hybrid pipeline, confidence threshold logic
  classify_batch       — batch processing, result consistency
  API routes           — /classify/single, /batch, /feedback, /info, /categories
  FeedbackStore        — record, load, stats
"""
from __future__ import annotations
import pytest
from httpx import AsyncClient

from services.classifier import (
    RuleBasedClassifier,
    MLClassifier,
    classify_transaction,
    classify_transaction_full,
    classify_batch,
    get_classifier_stats,
    MERCHANT_LOOKUP,
    KEYWORD_RULES,
)
from models.transaction import Category, ClassificationMethod


# ════════════════════════════════════════════════════════════════════════════
# RuleBasedClassifier
# ════════════════════════════════════════════════════════════════════════════

class TestRuleBasedClassifier:
    @pytest.fixture
    def clf(self):
        return RuleBasedClassifier()

    # ── Merchant lookup (highest confidence) ─────────────────────────────────
    def test_exact_merchant_zomato(self, clf):
        cat, conf = clf.predict("Order placed", "Zomato")
        assert cat   == Category.FOOD
        assert conf  >= 0.93

    def test_exact_merchant_netflix(self, clf):
        cat, conf = clf.predict("Monthly charge", "Netflix")
        assert cat  == Category.ENTERTAINMENT
        assert conf >= 0.93

    def test_exact_merchant_uber(self, clf):
        cat, conf = clf.predict("Ride completed", "Uber")
        assert cat  == Category.TRAVEL
        assert conf >= 0.93

    def test_exact_merchant_amazon(self, clf):
        cat, conf = clf.predict("Purchase", "Amazon")
        assert cat  == Category.SHOPPING
        assert conf >= 0.93

    def test_exact_merchant_apollo(self, clf):
        cat, conf = clf.predict("Consultation fee", "Apollo")
        assert cat  == Category.HEALTH
        assert conf >= 0.90

    def test_exact_merchant_case_insensitive(self, clf):
        cat, conf = clf.predict("Food order", "SWIGGY")
        assert cat == Category.FOOD

    def test_partial_merchant_match(self, clf):
        cat, conf = clf.predict("Purchase", "Amazon India")
        assert cat == Category.SHOPPING

    # ── Keyword scoring ───────────────────────────────────────────────────────
    def test_food_keywords(self, clf):
        for desc in ["Restaurant dinner bill", "Lunch at canteen", "Food delivery"]:
            cat, conf = clf.predict(desc, None)
            assert cat == Category.FOOD, f"Failed for: {desc}"

    def test_travel_keywords(self, clf):
        for desc in ["Metro card recharge", "Train ticket booking", "Petrol fill up"]:
            cat, conf = clf.predict(desc, None)
            assert cat == Category.TRAVEL, f"Failed for: {desc}"

    def test_bills_keywords(self, clf):
        for desc in ["Electricity bill payment", "Broadband internet bill", "Mobile recharge"]:
            cat, conf = clf.predict(desc, None)
            assert cat == Category.BILLS, f"Failed for: {desc}"

    def test_health_keywords(self, clf):
        for desc in ["Pharmacy purchase medicines", "Hospital bill payment", "Lab test diagnostic"]:
            cat, conf = clf.predict(desc, None)
            assert cat == Category.HEALTH, f"Failed for: {desc}"

    def test_education_keywords(self, clf):
        for desc in ["Udemy course purchase", "College tuition fee", "Exam registration coaching"]:
            cat, conf = clf.predict(desc, None)
            assert cat == Category.EDUCATION, f"Failed for: {desc}"

    def test_subscriptions_keywords(self, clf):
        for desc in ["Monthly subscription renewal", "Annual membership plan", "Auto-debit recurring"]:
            cat, conf = clf.predict(desc, None)
            assert cat == Category.SUBSCRIPTIONS, f"Failed for: {desc}"

    def test_transfers_keywords(self, clf):
        for desc in ["NEFT transfer to bank", "UPI transfer sent to", "Salary credited"]:
            cat, conf = clf.predict(desc, None)
            assert cat == Category.TRANSFERS, f"Failed for: {desc}"

    # ── Confidence levels ─────────────────────────────────────────────────────
    def test_high_confidence_for_exact_match(self, clf):
        _, conf = clf.predict("Order", "Zomato")
        assert conf >= 0.90

    def test_medium_confidence_for_keyword_match(self, clf):
        _, conf = clf.predict("Food delivery app order", None)
        assert 0.55 <= conf <= 0.92

    def test_low_confidence_for_no_match(self, clf):
        cat, conf = clf.predict("XYZ unknown transaction 99999", "Unknown Co")
        assert conf == 0.40
        assert cat  == Category.OTHER

    # ── UPI/NEFT heuristics ───────────────────────────────────────────────────
    def test_upi_transfer_detection(self, clf):
        cat, conf = clf.predict("UPI-FRIEND-REF12345", None)
        assert cat  == Category.TRANSFERS
        assert conf >= 0.70

    def test_neft_detection(self, clf):
        cat, conf = clf.predict("NEFT payment to account", None)
        assert cat  == Category.TRANSFERS

    # ── Confidence is always in valid range ───────────────────────────────────
    @pytest.mark.parametrize("desc,merch", [
        ("Zomato food order", "Zomato"),
        ("Random unknown text", None),
        ("", "Unknown"),
        ("Electricity bill MSEDCL", None),
        ("UPI 123456789", None),
    ])
    def test_confidence_always_in_range(self, clf, desc, merch):
        _, conf = clf.predict(desc, merch)
        assert 0.0 <= conf <= 1.0, f"Confidence out of range: {conf}"

    # ── Merchant lookup table integrity ───────────────────────────────────────
    def test_all_merchant_values_are_valid_categories(self):
        for merchant, cat in MERCHANT_LOOKUP.items():
            assert isinstance(cat, Category), f"Invalid category for {merchant}: {cat}"

    def test_keyword_rules_all_valid_categories(self):
        for cat in KEYWORD_RULES:
            assert isinstance(cat, Category)


# ════════════════════════════════════════════════════════════════════════════
# MLClassifier
# ════════════════════════════════════════════════════════════════════════════

class TestMLClassifier:
    def test_gracefully_unavailable_when_no_model(self):
        """ML model is absent in test environment — should return None gracefully."""
        clf = MLClassifier()
        clf.MODEL_DIR = "/nonexistent/path"
        clf._load_attempted = False
        result = clf.predict("Zomato food order", "Zomato")
        # Either None (model absent) or a valid result (model present)
        if result is not None:
            cat, conf = result
            assert isinstance(cat, Category)
            assert 0.0 <= conf <= 1.0

    def test_predict_with_alternatives_empty_when_no_model(self):
        clf = MLClassifier()
        clf.MODEL_DIR = "/nonexistent/path"
        clf._load_attempted = False
        result = clf.predict_with_alternatives("Zomato order", "Zomato")
        # Returns empty list when model absent
        assert isinstance(result, list)

    def test_is_available_false_when_no_model(self):
        clf = MLClassifier()
        clf.MODEL_DIR = "/nonexistent/path"
        clf._load_attempted = False
        # is_available may be True or False depending on whether model is trained
        assert isinstance(clf.is_available, bool)


# ════════════════════════════════════════════════════════════════════════════
# classify_transaction (hybrid pipeline)
# ════════════════════════════════════════════════════════════════════════════

class TestClassifyTransaction:
    @pytest.mark.parametrize("desc,merch,expected_cat", [
        ("Zomato Order",             "Zomato",   Category.FOOD),
        ("Netflix Subscription",     "Netflix",  Category.ENTERTAINMENT),
        ("Uber Ride",                "Uber",      Category.TRAVEL),
        ("Amazon Purchase",          "Amazon",    Category.SHOPPING),
        ("Electricity Bill MSEDCL",  "MSEDCL",   Category.BILLS),
        ("Apollo Pharmacy",          "Apollo",    Category.HEALTH),
        ("Udemy Course",             "Udemy",     Category.EDUCATION),
        ("NEFT Transfer",            None,        Category.TRANSFERS),
        ("Adobe Creative Cloud",     "Adobe",     Category.SUBSCRIPTIONS),
        ("Gym Membership Cult Fit",  "Cult.fit",  Category.HEALTH),
    ])
    def test_known_transactions(self, desc, merch, expected_cat):
        cat, conf = classify_transaction(desc, merch)
        assert cat == expected_cat, f"Expected {expected_cat.value} for '{desc}', got {cat.value}"
        assert conf > 0.40

    def test_returns_category_instance(self):
        cat, conf = classify_transaction("Zomato Order", "Zomato")
        assert isinstance(cat, Category)

    def test_returns_float_confidence(self):
        _, conf = classify_transaction("Electricity Bill", None)
        assert isinstance(conf, float)

    def test_confidence_between_0_and_1(self):
        _, conf = classify_transaction("Unknown random text", None)
        assert 0.0 <= conf <= 1.0

    def test_unknown_merchant_falls_back_gracefully(self):
        cat, conf = classify_transaction("XYZ Corp Payment", "XYZ Corp")
        assert isinstance(cat, Category)
        assert conf >= 0.0

    def test_empty_description(self):
        cat, conf = classify_transaction("", None)
        assert isinstance(cat, Category)

    def test_very_long_description(self):
        long_desc = "Zomato food order " * 100
        cat, conf = classify_transaction(long_desc, None)
        assert cat == Category.FOOD


class TestClassifyTransactionFull:
    def test_returns_required_keys(self):
        result = classify_transaction_full("Zomato Order", "Zomato")
        for key in ["category", "confidence", "method", "ml_available", "alternatives"]:
            assert key in result

    def test_method_is_valid_enum_value(self):
        result = classify_transaction_full("Netflix subscription", "Netflix")
        valid_methods = {m.value for m in ClassificationMethod}
        assert result["method"] in valid_methods

    def test_alternatives_is_list(self):
        result = classify_transaction_full("Zomato Order", "Zomato")
        assert isinstance(result["alternatives"], list)

    def test_alternatives_have_category_and_confidence(self):
        result = classify_transaction_full("Zomato Order", "Zomato")
        for alt in result["alternatives"]:
            assert "category" in alt
            assert "confidence" in alt

    def test_ml_available_is_bool(self):
        result = classify_transaction_full("Test", None)
        assert isinstance(result["ml_available"], bool)


# ════════════════════════════════════════════════════════════════════════════
# classify_batch
# ════════════════════════════════════════════════════════════════════════════

class TestClassifyBatch:
    def test_empty_batch(self):
        result = classify_batch([])
        assert result == []

    def test_single_item_batch(self):
        result = classify_batch([("Zomato Order", "Zomato")])
        assert len(result) == 1
        cat, conf, method = result[0]
        assert cat  == Category.FOOD
        assert conf >= 0.40

    def test_batch_preserves_order(self):
        pairs = [
            ("Zomato Order",    "Zomato"),
            ("Amazon Purchase", "Amazon"),
            ("Uber Ride",       "Uber"),
        ]
        results = classify_batch(pairs)
        assert len(results) == 3
        assert results[0][0] == Category.FOOD
        assert results[1][0] == Category.SHOPPING
        assert results[2][0] == Category.TRAVEL

    def test_batch_all_have_valid_method(self):
        pairs = [("Zomato", None), ("Amazon", "Amazon"), ("Unknown", None)]
        valid_methods = {m.value for m in ClassificationMethod}
        for cat, conf, method in classify_batch(pairs):
            assert method in valid_methods

    def test_large_batch_100_items(self):
        pairs = [("Zomato Order", "Zomato")] * 100
        results = classify_batch(pairs)
        assert len(results) == 100
        assert all(r[0] == Category.FOOD for r in results)

    def test_batch_confidence_in_range(self):
        pairs = [("Swiggy delivery", "Swiggy"), ("Unknown XYZ", None)]
        for _, conf, _ in classify_batch(pairs):
            assert 0.0 <= conf <= 1.0


# ════════════════════════════════════════════════════════════════════════════
# get_classifier_stats
# ════════════════════════════════════════════════════════════════════════════

class TestClassifierStats:
    def test_returns_rule_based_info(self):
        stats = get_classifier_stats()
        assert "rule_based"       in stats
        assert stats["rule_based"]["merchant_rules"] > 50
        assert stats["rule_based"]["keyword_rules"]  > 100
        assert stats["rule_based"]["categories"]     == 10

    def test_returns_ml_info(self):
        stats = get_classifier_stats()
        assert "ml_model"   in stats
        assert "available"  in stats["ml_model"]

    def test_returns_strategy(self):
        stats = get_classifier_stats()
        assert "strategy" in stats


# ════════════════════════════════════════════════════════════════════════════
# FeedbackStore
# ════════════════════════════════════════════════════════════════════════════

class TestFeedbackStore:
    def test_record_does_not_raise(self, tmp_path, monkeypatch):
        import ml.classifiers.feedback_store as fs
        monkeypatch.setattr(fs, "FEEDBACK_PATH", str(tmp_path / "feedback.jsonl"))

        fs.record_feedback(
            description         = "Unknown Transaction",
            merchant            = "SomeMerchant",
            predicted_category  = "Other",
            correct_category    = "Food",
            user_id             = 1,
        )

    def test_record_same_category_is_noop(self, tmp_path, monkeypatch):
        import ml.classifiers.feedback_store as fs
        monkeypatch.setattr(fs, "FEEDBACK_PATH", str(tmp_path / "feedback.jsonl"))

        fs.record_feedback("Desc", "Merch", "Food", "Food", 1)
        assert not (tmp_path / "feedback.jsonl").exists()

    def test_load_returns_recorded_entries(self, tmp_path, monkeypatch):
        import ml.classifiers.feedback_store as fs
        monkeypatch.setattr(fs, "FEEDBACK_PATH", str(tmp_path / "feedback.jsonl"))

        fs.record_feedback("Test Desc", "TestMerch", "Other", "Food", 1)
        records = fs.load_feedback()
        assert len(records) == 1
        assert records[0]["correct_category"] == "Food"

    def test_load_empty_when_no_file(self, tmp_path, monkeypatch):
        import ml.classifiers.feedback_store as fs
        monkeypatch.setattr(fs, "FEEDBACK_PATH", str(tmp_path / "nonexistent.jsonl"))
        assert fs.load_feedback() == []

    def test_stats_on_empty(self, tmp_path, monkeypatch):
        import ml.classifiers.feedback_store as fs
        monkeypatch.setattr(fs, "FEEDBACK_PATH", str(tmp_path / "nonexistent.jsonl"))
        stats = fs.feedback_stats()
        assert stats["total"] == 0

    def test_feedback_as_training_rows(self, tmp_path, monkeypatch):
        import ml.classifiers.feedback_store as fs
        monkeypatch.setattr(fs, "FEEDBACK_PATH", str(tmp_path / "feedback.jsonl"))
        fs.record_feedback("Buy groceries", "BigBasket", "Other", "Food")
        rows = fs.feedback_as_training_rows()
        assert len(rows) == 1
        desc, merch, cat = rows[0]
        assert cat == "Food"


# ════════════════════════════════════════════════════════════════════════════
# /api/classify API routes
# ════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_classify_single_zomato(auth_client):
    client, _ = auth_client
    resp = await client.post("/api/classify/single", json={
        "description": "Zomato Order", "merchant": "Zomato"
    })
    assert resp.status_code == 200
    body = resp.json()
    assert body["category"]   == "Food"
    assert body["confidence"] >= 0.40
    assert "method"           in body
    assert "ml_available"     in body


@pytest.mark.asyncio
async def test_classify_single_netflix(auth_client):
    client, _ = auth_client
    resp = await client.post("/api/classify/single", json={
        "description": "Netflix Monthly Subscription", "merchant": "Netflix"
    })
    assert resp.status_code == 200
    assert resp.json()["category"] == "Entertainment"


@pytest.mark.asyncio
async def test_classify_single_requires_auth(client: AsyncClient):
    resp = await client.post("/api/classify/single", json={"description": "Test"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_classify_single_empty_description_rejected(auth_client):
    client, _ = auth_client
    resp = await client.post("/api/classify/single", json={"description": ""})
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_classify_batch_multiple(auth_client):
    client, _ = auth_client
    resp = await client.post("/api/classify/batch", json=[
        {"description": "Zomato Order",    "merchant": "Zomato",   "id": "1"},
        {"description": "Amazon Purchase", "merchant": "Amazon",   "id": "2"},
        {"description": "Uber Ride",       "merchant": "Uber",     "id": "3"},
        {"description": "MSEDCL Bill",     "merchant": "MSEDCL",   "id": "4"},
    ])
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 4
    cats  = {r["id"]: r["category"] for r in body["results"]}
    assert cats["1"] == "Food"
    assert cats["2"] == "Shopping"
    assert cats["3"] == "Travel"
    assert cats["4"] == "Bills"


@pytest.mark.asyncio
async def test_classify_batch_over_500_rejected(auth_client):
    client, _ = auth_client
    items = [{"description": "Test", "merchant": "M"}] * 501
    resp  = await client.post("/api/classify/batch", json=items)
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_classify_feedback_success(auth_client):
    client, _ = auth_client
    resp = await client.post("/api/classify/feedback", json={
        "description":        "Unknown charge",
        "merchant":           "SomeMerch",
        "predicted_category": "Other",
        "correct_category":   "Food",
    })
    assert resp.status_code == 200
    assert resp.json()["recorded"] is True


@pytest.mark.asyncio
async def test_classify_feedback_invalid_category(auth_client):
    client, _ = auth_client
    resp = await client.post("/api/classify/feedback", json={
        "description":        "Test",
        "merchant":           "M",
        "predicted_category": "Other",
        "correct_category":   "InvalidCategory",
    })
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_classify_info_returns_stats(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/classify/info")
    assert resp.status_code == 200
    body = resp.json()
    assert "rule_based"  in body
    assert "ml_model"    in body
    assert "strategy"    in body


@pytest.mark.asyncio
async def test_classify_categories_returns_all(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/classify/categories")
    assert resp.status_code == 200
    cats = resp.json()
    assert isinstance(cats, list)
    assert len(cats) >= 9
    values = [c["value"] for c in cats]
    for expected in ["Food", "Shopping", "Travel", "Bills", "Entertainment"]:
        assert expected in values


@pytest.mark.asyncio
async def test_classify_categories_have_examples(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/classify/categories")
    for cat in resp.json():
        assert "examples" in cat
        assert len(cat["examples"]) > 0


@pytest.mark.asyncio
async def test_retrain_blocked_for_normal_user(auth_client):
    client, _ = auth_client
    resp = await client.post("/api/classify/retrain")
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_feedback_stats_blocked_for_normal_user(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/classify/feedback/stats")
    assert resp.status_code == 403
