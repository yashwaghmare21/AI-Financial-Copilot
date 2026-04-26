"""
api/routes/transactions.py — Transaction CRUD, CSV upload, SMS parsing.

Routes
──────
GET    /api/transactions/               Paginated list with filters
POST   /api/transactions/               Create single transaction
GET    /api/transactions/stats/summary  Quick count/amount summary
GET    /api/transactions/:id            Get one transaction
PATCH  /api/transactions/:id            Update transaction fields
DELETE /api/transactions/:id            Delete one transaction
DELETE /api/transactions/               Bulk delete (JSON body with ids list)

CSV Upload
──────────
POST   /api/transactions/upload         Upload CSV bank statement (main entry point)
GET    /api/transactions/upload/preview Preview parsed rows WITHOUT saving
GET    /api/transactions/upload/formats List all supported bank formats
POST   /api/transactions/parse-sms      Parse a raw SMS string
"""
from __future__ import annotations
import io
import json
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, status
from pydantic import BaseModel
from sqlalchemy import select, func, desc, and_
from sqlalchemy.ext.asyncio import AsyncSession

from api.middleware.auth import get_current_user, RateLimiter
from db.session import get_db
from models.user import User
from models.transaction import Transaction, TransactionType, TransactionSource, ClassificationMethod
from models.schemas import (
    TransactionCreate, TransactionUpdate, TransactionOut,
    TransactionPage, MessageResponse, UploadResult as UploadResultSchema,
)
from services.classifier import classify_transaction
from services.upload import upload_service, validate_upload
from services.upload.csv_parser import CSVParser
from services.upload.bank_profiles import BANK_PROFILES

router = APIRouter(prefix="/api/transactions", tags=["Transactions"])

# Rate-limit uploads to 10 per hour per IP
_upload_limiter = RateLimiter(max_calls=10, window_seconds=3600)


# ── Local request schemas ─────────────────────────────────────────────────────

class BulkDeleteRequest(BaseModel):
    ids: list[int]


class SMSParseRequest(BaseModel):
    sms_text: str
    sent_at:  Optional[datetime] = None


# ── Shared query helpers ──────────────────────────────────────────────────────

def _base_query(user_id: int):
    return select(Transaction).where(Transaction.user_id == user_id)


def _apply_filters(query, category, transaction_type, merchant, flagged, date_from, date_to):
    if category:
        query = query.where(Transaction.category == category)
    if transaction_type:
        query = query.where(Transaction.transaction_type == transaction_type)
    if merchant:
        query = query.where(Transaction.merchant.ilike(f"%{merchant}%"))
    if flagged is not None:
        query = query.where(Transaction.is_flagged == flagged)
    if date_from:
        query = query.where(Transaction.date >= date_from)
    if date_to:
        query = query.where(Transaction.date <= date_to)
    return query


# ════════════════════════════════════════════════════════════════════════════
# CSV UPLOAD ROUTES
# ════════════════════════════════════════════════════════════════════════════

@router.post(
    "/upload",
    response_model=UploadResultSchema,
    status_code=status.HTTP_200_OK,
    summary="Upload bank statement CSV",
    dependencies=[Depends(_upload_limiter)],
)
async def upload_bank_statement(
    file:         UploadFile        = File(..., description="Bank statement CSV file (max 10 MB)"),
    current_user: User              = Depends(get_current_user),
    db:           AsyncSession      = Depends(get_db),
):
    """
    Upload a bank statement CSV and import transactions.

    **Supported banks** (auto-detected from column names):
    - HDFC Bank · SBI · ICICI Bank · Axis Bank
    - Kotak · Yes Bank · IndusInd · IDFC First Bank
    - Any generic CSV with `date`, `description`, `amount` / `debit` / `credit` columns

    **Processing pipeline:**
    1. Validate file size (max 10 MB) and extension
    2. Auto-detect encoding (UTF-8, Latin-1, CP1252)
    3. Auto-detect bank format from column headers
    4. Parse dates, amounts, merchants using pandas
    5. AI-classify each transaction into spending categories
    6. Deduplicate against existing transactions in your account
    7. Batch-insert new transactions to PostgreSQL

    **Returns** a rich result with:
    - `inserted` — number of new transactions saved
    - `duplicates_db` — rows already in your account (skipped)
    - `bank_detected` — which bank format was recognised
    - `parse_errors` — per-row errors (first 20 shown)
    """
    filename = file.filename or "upload.csv"
    raw_bytes = await file.read()
    content_type = file.content_type or "text/csv"

    # Pre-validate before starting expensive parsing
    validation = validate_upload(filename, content_type, len(raw_bytes))
    if not validation.is_valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": "File validation failed.", "errors": validation.errors},
        )

    # Run full pipeline
    result = await upload_service.process(
        raw_bytes    = raw_bytes,
        filename     = filename,
        content_type = content_type,
        user         = current_user,
        db           = db,
    )

    # Convert service result → Pydantic schema
    return UploadResultSchema(
        filename          = result.filename,
        bank_detected     = result.bank_detected,
        file_size_bytes   = result.file_size_bytes,
        total_rows        = result.total_rows,
        parsed_rows       = result.parsed_rows,
        inserted          = result.inserted,
        duplicates_csv    = result.duplicates_csv,
        duplicates_db     = result.duplicates_db,
        skipped           = result.skipped,
        total_debit       = result.total_debit,
        total_credit      = result.total_credit,
        currency          = result.currency,
        date_range        = result.date_range,
        auto_classified   = result.auto_classified,
        manual_classified = result.manual_classified,
        avg_confidence    = result.avg_confidence,
        flagged_count     = result.flagged_count,
        processing_ms     = result.processing_ms,
        parse_errors      = [
            {"row": e["row"], "reason": e["reason"]}
            for e in result.parse_errors[:20]
        ],
    )


@router.post(
    "/upload/preview",
    summary="Preview CSV without saving",
)
async def preview_bank_statement(
    file:         UploadFile   = File(...),
    current_user: User         = Depends(get_current_user),
):
    """
    Parse a bank statement CSV and return the first 20 rows as a preview,
    WITHOUT saving anything to the database.

    Useful for the frontend to show the user what will be imported before
    they confirm the upload.
    """
    filename  = file.filename or "upload.csv"
    raw_bytes = await file.read()

    validation = validate_upload(filename, file.content_type or "", len(raw_bytes))
    if not validation.is_valid:
        raise HTTPException(status_code=400, detail={"errors": validation.errors})

    parser = CSVParser()
    parsed_rows, summary = parser.parse(raw_bytes, filename)

    preview = []
    for row in parsed_rows[:20]:
        from services.classifier import classify_transaction
        if row.category:
            cat, conf = row.category, 1.0
        else:
            cat_enum, conf = classify_transaction(row.description, row.merchant)
            cat = cat_enum.value
        preview.append({
            "row_number":       row.row_number,
            "date":             str(row.date.date()),
            "description":      row.description,
            "merchant":         row.merchant,
            "amount":           row.amount,
            "transaction_type": row.transaction_type,
            "category":         cat,
            "ai_confidence":    round(conf, 2),
            "balance_after":    row.balance_after,
            "reference_id":     row.reference_id,
            "currency":         row.currency,
        })

    return {
        "bank_detected":  summary.bank_detected,
        "total_rows":     summary.total_rows,
        "preview_count":  len(preview),
        "total_debit":    summary.total_debit,
        "total_credit":   summary.total_credit,
        "date_range":     summary.date_range,
        "parse_errors":   summary.parse_errors[:10],
        "transactions":   preview,
    }


@router.get(
    "/upload/formats",
    summary="List supported bank CSV formats",
)
async def list_supported_formats(
    _: User = Depends(get_current_user),
):
    """
    Returns all supported bank statement formats with their column requirements.
    Useful for showing users which banks are supported and what column names
    their CSV should have.
    """
    formats = []
    for key, profile in BANK_PROFILES.items():
        cm = profile.columns
        formats.append({
            "key":            key,
            "bank_name":      profile.bank_name,
            "required_cols":  profile.fingerprint_cols,
            "date_formats":   profile.date_formats,
            "currency":       profile.currency,
            "has_balance_col": cm.balance is not None,
            "has_separate_debit_credit": cm.debit is not None,
        })
    return {"formats": formats, "total": len(formats)}


# ════════════════════════════════════════════════════════════════════════════
# TRANSACTION CRUD
# ════════════════════════════════════════════════════════════════════════════

@router.get("/", response_model=TransactionPage)
async def list_transactions(
    page: int      = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    category:         Optional[str]      = None,
    transaction_type: Optional[str]      = None,
    merchant:         Optional[str]      = None,
    flagged:          Optional[bool]     = None,
    date_from:        Optional[datetime] = None,
    date_to:          Optional[datetime] = None,
    sort_by:  str = Query("date",  pattern="^(date|amount|created_at)$"),
    sort_dir: str = Query("desc",  pattern="^(asc|desc)$"),
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Paginated, filterable transaction list with full sorting support."""
    base = _base_query(current_user.id)
    base = _apply_filters(base, category, transaction_type, merchant, flagged, date_from, date_to)

    count_q = select(func.count()).select_from(base.subquery())
    total   = (await db.execute(count_q)).scalar_one()

    sort_col = getattr(Transaction, sort_by)
    order_fn = desc if sort_dir == "desc" else lambda c: c
    base = base.order_by(order_fn(sort_col))

    offset = (page - 1) * page_size
    result = await db.execute(base.offset(offset).limit(page_size))
    items  = result.scalars().all()

    return TransactionPage(
        items=items, total=total, page=page,
        page_size=page_size, has_next=(offset + page_size) < total,
    )


@router.post("/", response_model=TransactionOut, status_code=status.HTTP_201_CREATED)
async def create_transaction(
    payload:      TransactionCreate,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Manually create a single transaction. Category is auto-assigned if omitted."""
    if payload.category:
        category, confidence, method = (
            payload.category, 1.0, ClassificationMethod.MANUAL
        )
    else:
        cat_enum, confidence = classify_transaction(payload.description, payload.merchant)
        category = cat_enum.value
        method   = ClassificationMethod.RULE_BASED

    txn = Transaction(
        user_id               = current_user.id,
        date                  = payload.date,
        description           = payload.description,
        merchant              = payload.merchant,
        amount                = payload.amount,
        currency              = payload.currency,
        transaction_type      = TransactionType(payload.transaction_type),
        category              = category,
        sub_category          = payload.sub_category,
        balance_after         = payload.balance_after,
        ai_confidence         = confidence,
        classification_method = method,
        notes                 = payload.notes,
        tags                  = payload.tags,
        reference_id          = payload.reference_id,
        source                = TransactionSource(payload.source),
        raw_sms               = payload.raw_sms,
    )
    db.add(txn)
    await db.flush()
    return txn


@router.get("/stats/summary")
async def transaction_summary(
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Quick aggregate stats without loading all rows."""
    q = select(
        func.count(Transaction.id).label("total"),
        func.sum(Transaction.amount).filter(
            Transaction.transaction_type == TransactionType.DEBIT
        ).label("total_debit"),
        func.sum(Transaction.amount).filter(
            Transaction.transaction_type == TransactionType.CREDIT
        ).label("total_credit"),
        func.count(Transaction.id).filter(Transaction.is_flagged == True).label("flagged"),
    ).where(Transaction.user_id == current_user.id)

    row = (await db.execute(q)).one()
    return {
        "total_transactions": row.total   or 0,
        "total_debit":        round(row.total_debit  or 0, 2),
        "total_credit":       round(row.total_credit or 0, 2),
        "flagged_count":      row.flagged or 0,
    }


@router.get("/{txn_id}", response_model=TransactionOut)
async def get_transaction(
    txn_id:       int,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Transaction).where(
            and_(Transaction.id == txn_id, Transaction.user_id == current_user.id)
        )
    )
    txn = result.scalar_one_or_none()
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found.")
    return txn


@router.patch("/{txn_id}", response_model=TransactionOut)
async def update_transaction(
    txn_id:       int,
    payload:      TransactionUpdate,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Partially update a transaction. Re-classifies if description/merchant changes."""
    result = await db.execute(
        select(Transaction).where(
            and_(Transaction.id == txn_id, Transaction.user_id == current_user.id)
        )
    )
    txn = result.scalar_one_or_none()
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found.")

    should_reclassify = (
        payload.category is None
        and (payload.description is not None or payload.merchant is not None)
    )
    for field, value in payload.model_dump(exclude_none=True).items():
        setattr(txn, field, value)

    if should_reclassify:
        cat_enum, confidence = classify_transaction(txn.description, txn.merchant)
        txn.category              = cat_enum.value
        txn.ai_confidence         = confidence
        txn.classification_method = ClassificationMethod.RULE_BASED

    await db.flush()
    return txn


@router.delete("/{txn_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_transaction(
    txn_id:       int,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Transaction).where(
            and_(Transaction.id == txn_id, Transaction.user_id == current_user.id)
        )
    )
    txn = result.scalar_one_or_none()
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found.")
    await db.delete(txn)


@router.delete("/", response_model=MessageResponse)
async def bulk_delete_transactions(
    payload:      BulkDeleteRequest,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Transaction).where(
            and_(
                Transaction.id.in_(payload.ids),
                Transaction.user_id == current_user.id,
            )
        )
    )
    txns    = result.scalars().all()
    deleted = len(txns)
    for txn in txns:
        await db.delete(txn)
    return MessageResponse(message=f"Deleted {deleted} transaction(s).")


# ════════════════════════════════════════════════════════════════════════════
# SMS PARSING
# ════════════════════════════════════════════════════════════════════════════

@router.post("/parse-sms", response_model=TransactionOut, status_code=status.HTTP_201_CREATED)
async def parse_sms(
    payload:      SMSParseRequest,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Parse a raw bank SMS string into a transaction and save it."""
    import re

    sms      = payload.sms_text
    amount   = _parse_sms_amount(sms)
    merchant = _parse_sms_merchant(sms)
    t_type   = "debit" if any(
        w in sms.lower() for w in ["debited", "spent", "payment", "paid"]
    ) else "credit"
    txn_date    = payload.sent_at or datetime.now()
    description = sms[:500]

    cat_enum, confidence = classify_transaction(description, merchant)

    txn = Transaction(
        user_id               = current_user.id,
        date                  = txn_date,
        description           = description,
        merchant              = merchant,
        amount                = amount,
        transaction_type      = TransactionType(t_type),
        category              = cat_enum.value,
        ai_confidence         = confidence,
        classification_method = ClassificationMethod.RULE_BASED,
        source                = TransactionSource.SMS,
        raw_sms               = payload.sms_text,
    )
    db.add(txn)
    await db.flush()
    return txn


def _parse_sms_amount(sms: str) -> float:
    import re
    sms_clean = sms.replace(",", "")
    matches   = re.findall(r"(?:INR|Rs\.?|₹)\s*([\d]+(?:\.\d{1,2})?)", sms_clean, re.IGNORECASE)
    if matches:
        return float(matches[0])
    numbers = re.findall(r"\b(\d{2,7}(?:\.\d{1,2})?)\b", sms_clean)
    return float(numbers[0]) if numbers else 0.0


def _parse_sms_merchant(sms: str) -> Optional[str]:
    import re
    patterns = [
        r"(?:at|to|for|Info:|via)\s+([A-Z][A-Za-z0-9\s&]{2,30}?)(?:\.|,|$|\s+on\s)",
        r"(?:MERCHANT:|merchant:)\s*([A-Za-z0-9\s]{2,30})",
    ]
    for pat in patterns:
        m = re.search(pat, sms)
        if m:
            return m.group(1).strip()
    return None


# ── Local request schemas ─────────────────────────────────────────────────────

class BulkDeleteRequest(BaseModel):
    ids: list[int]

class SMSParseRequest(BaseModel):
    sms_text: str
    sent_at: Optional[datetime] = None


# ── Shared query helper ───────────────────────────────────────────────────────

def _base_query(user_id: int):
    return select(Transaction).where(Transaction.user_id == user_id)


def _apply_filters(query, category, transaction_type, merchant, flagged, date_from, date_to):
    if category:
        query = query.where(Transaction.category == category)
    if transaction_type:
        query = query.where(Transaction.transaction_type == transaction_type)
    if merchant:
        query = query.where(Transaction.merchant.ilike(f"%{merchant}%"))
    if flagged is not None:
        query = query.where(Transaction.is_flagged == flagged)
    if date_from:
        query = query.where(Transaction.date >= date_from)
    if date_to:
        query = query.where(Transaction.date <= date_to)
    return query


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get("/", response_model=TransactionPage)
async def list_transactions(
    page: int      = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    category: Optional[str]   = None,
    transaction_type: Optional[str] = None,
    merchant: Optional[str]   = None,
    flagged: Optional[bool]   = None,
    date_from: Optional[datetime] = None,
    date_to:   Optional[datetime] = None,
    sort_by: str   = Query("date", pattern="^(date|amount|created_at)$"),
    sort_dir: str  = Query("desc", pattern="^(asc|desc)$"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession   = Depends(get_db),
):
    """
    Paginated, filterable transaction list.
    Supports filtering by category, type, merchant, fraud flag, and date range.
    """
    base = _base_query(current_user.id)
    base = _apply_filters(base, category, transaction_type, merchant, flagged, date_from, date_to)

    # Total count for pagination metadata
    count_q = select(func.count()).select_from(base.subquery())
    total   = (await db.execute(count_q)).scalar_one()

    # Sorting
    sort_col = getattr(Transaction, sort_by)
    order_fn = desc if sort_dir == "desc" else lambda c: c
    base = base.order_by(order_fn(sort_col))

    # Pagination
    offset = (page - 1) * page_size
    result = await db.execute(base.offset(offset).limit(page_size))
    items  = result.scalars().all()

    return TransactionPage(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        has_next=(offset + page_size) < total,
    )


@router.post("/", response_model=TransactionOut, status_code=status.HTTP_201_CREATED)
async def create_transaction(
    payload: TransactionCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession   = Depends(get_db),
):
    """
    Manually create a single transaction.
    Category is auto-assigned by the AI classifier if not provided.
    """
    if payload.category:
        category   = payload.category
        confidence = 1.0
        method     = ClassificationMethod.MANUAL
    else:
        category, confidence = classify_transaction(payload.description, payload.merchant)
        category   = category.value
        method     = ClassificationMethod.RULE_BASED

    txn = Transaction(
        user_id            = current_user.id,
        date               = payload.date,
        description        = payload.description,
        merchant           = payload.merchant,
        amount             = payload.amount,
        currency           = payload.currency,
        transaction_type   = TransactionType(payload.transaction_type),
        category           = category,
        sub_category       = payload.sub_category,
        balance_after      = payload.balance_after,
        ai_confidence      = confidence,
        classification_method = method,
        notes              = payload.notes,
        tags               = payload.tags,
        reference_id       = payload.reference_id,
        source             = TransactionSource(payload.source),
        raw_sms            = payload.raw_sms,
    )
    db.add(txn)
    await db.flush()
    return txn


@router.get("/stats/summary")
async def transaction_summary(
    current_user: User = Depends(get_current_user),
    db: AsyncSession   = Depends(get_db),
):
    """Quick aggregate stats: total count, total debit, total credit, flagged count."""
    q = select(
        func.count(Transaction.id).label("total"),
        func.sum(Transaction.amount).filter(
            Transaction.transaction_type == TransactionType.DEBIT
        ).label("total_debit"),
        func.sum(Transaction.amount).filter(
            Transaction.transaction_type == TransactionType.CREDIT
        ).label("total_credit"),
        func.count(Transaction.id).filter(Transaction.is_flagged == True).label("flagged"),
    ).where(Transaction.user_id == current_user.id)

    row = (await db.execute(q)).one()
    return {
        "total_transactions": row.total or 0,
        "total_debit":        round(row.total_debit  or 0, 2),
        "total_credit":       round(row.total_credit or 0, 2),
        "flagged_count":      row.flagged or 0,
    }


@router.get("/{txn_id}", response_model=TransactionOut)
async def get_transaction(
    txn_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession   = Depends(get_db),
):
    """Retrieve a single transaction by ID."""
    result = await db.execute(
        select(Transaction).where(
            and_(Transaction.id == txn_id, Transaction.user_id == current_user.id)
        )
    )
    txn = result.scalar_one_or_none()
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found.")
    return txn


@router.patch("/{txn_id}", response_model=TransactionOut)
async def update_transaction(
    txn_id: int,
    payload: TransactionUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession   = Depends(get_db),
):
    """Partially update a transaction. Re-classifies if description/merchant changes."""
    result = await db.execute(
        select(Transaction).where(
            and_(Transaction.id == txn_id, Transaction.user_id == current_user.id)
        )
    )
    txn = result.scalar_one_or_none()
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found.")

    should_reclassify = (
        payload.category is None
        and (payload.description is not None or payload.merchant is not None)
    )

    update_fields = payload.model_dump(exclude_none=True)
    for field, value in update_fields.items():
        setattr(txn, field, value)

    if should_reclassify:
        new_cat, confidence = classify_transaction(txn.description, txn.merchant)
        txn.category             = new_cat.value
        txn.ai_confidence        = confidence
        txn.classification_method = ClassificationMethod.RULE_BASED

    await db.flush()
    return txn


@router.delete("/{txn_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_transaction(
    txn_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession   = Depends(get_db),
):
    """Delete a single transaction."""
    result = await db.execute(
        select(Transaction).where(
            and_(Transaction.id == txn_id, Transaction.user_id == current_user.id)
        )
    )
    txn = result.scalar_one_or_none()
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found.")
    await db.delete(txn)


@router.delete("/", response_model=MessageResponse)
async def bulk_delete_transactions(
    payload: BulkDeleteRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession   = Depends(get_db),
):
    """Delete multiple transactions by ID list. Only deletes records owned by the user."""
    result = await db.execute(
        select(Transaction).where(
            and_(
                Transaction.id.in_(payload.ids),
                Transaction.user_id == current_user.id,
            )
        )
    )
    txns = result.scalars().all()
    deleted = len(txns)
    for txn in txns:
        await db.delete(txn)
    return MessageResponse(message=f"Deleted {deleted} transaction(s).")


@router.post("/upload-csv", response_model=dict)
async def upload_csv(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession   = Depends(get_db),
):
    """
    Upload a CSV bank statement.

    Required columns : date, description, amount, transaction_type
    Optional columns : merchant, category, sub_category, currency,
                       balance_after, reference_id, notes, tags
    """
    if not file.filename or not file.filename.endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only .csv files are accepted.")

    content = await file.read()
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        text = content.decode("latin-1")

    reader   = csv.DictReader(io.StringIO(text))
    inserted = skipped = 0
    errors: list[str] = []

    for i, row in enumerate(reader, start=2):  # row 1 = header
        try:
            amount = float(
                row["amount"].replace(",", "").replace("₹", "").replace("$", "").strip()
            )
            date        = datetime.fromisoformat(row["date"].strip())
            description = row["description"].strip()
            merchant    = row.get("merchant", "").strip() or None
            t_type      = row.get("transaction_type", "debit").strip().lower()

            if "category" in row and row["category"].strip():
                category   = row["category"].strip()
                confidence = 1.0
                method     = ClassificationMethod.MANUAL
            else:
                cat_enum, confidence = classify_transaction(description, merchant)
                category   = cat_enum.value
                method     = ClassificationMethod.RULE_BASED

            txn = Transaction(
                user_id            = current_user.id,
                date               = date,
                description        = description,
                merchant           = merchant,
                amount             = amount,
                currency           = row.get("currency", "INR").strip() or "INR",
                transaction_type   = TransactionType(t_type),
                category           = category,
                sub_category       = row.get("sub_category", "").strip() or None,
                balance_after      = float(row["balance_after"]) if row.get("balance_after") else None,
                ai_confidence      = confidence,
                classification_method = method,
                source             = TransactionSource.CSV,
                reference_id       = row.get("reference_id", "").strip() or None,
                notes              = row.get("notes", "").strip() or None,
                tags               = row.get("tags", "").strip() or None,
            )
            db.add(txn)
            inserted += 1
        except Exception as e:
            skipped += 1
            errors.append(f"Row {i}: {e}")

    await db.flush()
    return {
        "inserted": inserted,
        "skipped":  skipped,
        "errors":   errors[:10],  # return first 10 parse errors
    }


@router.post("/parse-sms", response_model=TransactionOut, status_code=status.HTTP_201_CREATED)
async def parse_sms(
    payload: SMSParseRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession   = Depends(get_db),
):
    """
    Parse a raw bank SMS string into a transaction.

    Handles common formats like:
      'INR 1,200.00 debited from A/c XX1234 on 15-Jan-25. Info: ZOMATO'
      'Rs.450 spent on Amazon on 2025-01-15'
    """
    sms = payload.sms_text
    amount      = _parse_sms_amount(sms)
    merchant    = _parse_sms_merchant(sms)
    t_type      = "debit" if any(w in sms.lower() for w in ["debited", "spent", "payment", "paid"]) else "credit"
    txn_date    = payload.sent_at or datetime.now()
    description = sms[:500]

    category, confidence = classify_transaction(description, merchant)

    txn = Transaction(
        user_id            = current_user.id,
        date               = txn_date,
        description        = description,
        merchant           = merchant,
        amount             = amount,
        transaction_type   = TransactionType(t_type),
        category           = category.value,
        ai_confidence      = confidence,
        classification_method = ClassificationMethod.RULE_BASED,
        source             = TransactionSource.SMS,
        raw_sms            = payload.sms_text,
    )
    db.add(txn)
    await db.flush()
    return txn


# ── SMS parsing helpers ───────────────────────────────────────────────────────

def _parse_sms_amount(sms: str) -> float:
    """Extract the first decimal number from an SMS string."""
    import re
    sms_clean = sms.replace(",", "")
    matches   = re.findall(r"(?:INR|Rs\.?|₹)\s*([\d]+(?:\.\d{1,2})?)", sms_clean, re.IGNORECASE)
    if matches:
        return float(matches[0])
    numbers = re.findall(r"\b(\d{2,7}(?:\.\d{1,2})?)\b", sms_clean)
    return float(numbers[0]) if numbers else 0.0


def _parse_sms_merchant(sms: str) -> Optional[str]:
    """Extract merchant name from common SMS patterns."""
    import re
    patterns = [
        r"(?:at|to|for|Info:|via)\s+([A-Z][A-Za-z0-9\s&]{2,30}?)(?:\.|,|$|\s+on\s)",
        r"(?:MERCHANT:|merchant:)\s*([A-Za-z0-9\s]{2,30})",
    ]
    for pat in patterns:
        m = re.search(pat, sms)
        if m:
            return m.group(1).strip()
    return None
