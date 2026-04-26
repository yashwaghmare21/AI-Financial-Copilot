"""
services/upload/bank_profiles.py — Column mapping profiles for known bank CSV formats.

Each profile describes:
  • Which CSV columns map to our canonical fields
  • Date format string(s) to try
  • Amount sign convention (separate debit/credit cols vs signed single col)
  • Any bank-specific cleaning logic

Adding a new bank:
  1. Add a BankProfile entry to BANK_PROFILES
  2. Add its header fingerprint to HEADER_FINGERPRINTS
  3. Optionally override clean_description() in the parser
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ColumnMap:
    """Maps a bank's CSV column names to our canonical field names."""
    date:             str | list[str]    # column(s) containing transaction date
    description:      str | list[str]    # narration / description column(s)
    amount:           Optional[str]       = None   # signed amount (+ credit, - debit)
    debit:            Optional[str]       = None   # debit-only column
    credit:           Optional[str]       = None   # credit-only column
    balance:          Optional[str]       = None   # running balance column
    merchant:         Optional[str]       = None   # explicit merchant column
    reference_id:     Optional[str]       = None   # cheque/UTR/ref number
    category:         Optional[str]       = None   # pre-labelled category


@dataclass
class BankProfile:
    """Complete parsing profile for one bank's statement format."""
    bank_name:          str
    columns:            ColumnMap
    date_formats:       list[str]         # tried in order until one succeeds
    currency:           str = "INR"
    encoding:           str = "utf-8"     # fallback encodings tried automatically
    skip_rows:          int = 0           # header rows to skip before the column row
    debit_is_negative:  bool = False      # True when a single `amount` col uses negatives for debits
    strip_currency:     bool = True       # remove ₹ / Rs. / INR prefixes from amounts
    fingerprint_cols:   list[str] = field(default_factory=list)  # columns used to identify this bank


# ── Bank profiles ─────────────────────────────────────────────────────────────

BANK_PROFILES: dict[str, BankProfile] = {

    # ── Generic / app-native format ───────────────────────────────────────────
    "generic": BankProfile(
        bank_name     = "Generic / App Native",
        columns       = ColumnMap(
            date        = "date",
            description = "description",
            amount      = "amount",
            debit       = "debit",
            credit      = "credit",
            balance     = "balance_after",
            merchant    = "merchant",
            reference_id= "reference_id",
            category    = "category",
        ),
        date_formats  = [
            "%Y-%m-%d", "%Y-%m-%dT%H:%M:%S",
            "%d/%m/%Y", "%d-%m-%Y",
            "%m/%d/%Y",
        ],
        fingerprint_cols = ["date", "description", "amount", "transaction_type"],
    ),

    # ── HDFC Bank ─────────────────────────────────────────────────────────────
    "hdfc": BankProfile(
        bank_name     = "HDFC Bank",
        columns       = ColumnMap(
            date        = "Date",
            description = "Narration",
            debit       = "Withdrawal Amt.",
            credit      = "Deposit Amt.",
            balance     = "Closing Balance",
            reference_id= "Chq./Ref.No.",
        ),
        date_formats  = ["%d/%m/%y", "%d/%m/%Y", "%d-%m-%Y"],
        skip_rows     = 0,
        fingerprint_cols = ["Date", "Narration", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"],
    ),

    # ── SBI (State Bank of India) ─────────────────────────────────────────────
    "sbi": BankProfile(
        bank_name     = "State Bank of India",
        columns       = ColumnMap(
            date        = "Txn Date",
            description = "Description",
            debit       = "Debit",
            credit      = "Credit",
            balance     = "Balance",
            reference_id= "Ref No./Cheque No.",
        ),
        date_formats  = ["%d %b %Y", "%d/%m/%Y", "%d-%m-%Y"],
        fingerprint_cols = ["Txn Date", "Description", "Debit", "Credit", "Balance"],
    ),

    # ── ICICI Bank ────────────────────────────────────────────────────────────
    "icici": BankProfile(
        bank_name     = "ICICI Bank",
        columns       = ColumnMap(
            date        = "Transaction Date",
            description = "Transaction Remarks",
            debit       = "Withdrawal Amount (INR )",
            credit      = "Deposit Amount (INR )",
            balance     = "Available Balance (INR )",
        ),
        date_formats  = ["%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d"],
        fingerprint_cols = ["Transaction Date", "Transaction Remarks", "Withdrawal Amount (INR )"],
    ),

    # ── Axis Bank ─────────────────────────────────────────────────────────────
    "axis": BankProfile(
        bank_name     = "Axis Bank",
        columns       = ColumnMap(
            date        = "Tran Date",
            description = "PARTICULARS",
            debit       = "DR",
            credit      = "CR",
            balance     = "BAL",
        ),
        date_formats  = ["%d-%m-%Y", "%d/%m/%Y"],
        fingerprint_cols = ["Tran Date", "PARTICULARS", "DR", "CR", "BAL"],
    ),

    # ── Kotak Mahindra Bank ───────────────────────────────────────────────────
    "kotak": BankProfile(
        bank_name     = "Kotak Mahindra Bank",
        columns       = ColumnMap(
            date        = "Transaction Date",
            description = "Description",
            debit       = "Debit Amount",
            credit      = "Credit Amount",
            balance     = "Balance",
        ),
        date_formats  = ["%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d"],
        fingerprint_cols = ["Transaction Date", "Description", "Debit Amount", "Credit Amount"],
    ),

    # ── Yes Bank ──────────────────────────────────────────────────────────────
    "yes_bank": BankProfile(
        bank_name     = "Yes Bank",
        columns       = ColumnMap(
            date        = "Date",
            description = "Narration",
            debit       = "DR Amount",
            credit      = "CR Amount",
            balance     = "Balance Amount",
        ),
        date_formats  = ["%d %b '%y", "%d/%m/%Y", "%d-%m-%Y"],
        fingerprint_cols = ["Date", "Narration", "DR Amount", "CR Amount", "Balance Amount"],
    ),

    # ── IndusInd Bank ─────────────────────────────────────────────────────────
    "indusind": BankProfile(
        bank_name     = "IndusInd Bank",
        columns       = ColumnMap(
            date        = "Value Date",
            description = "Particulars",
            debit       = "Debit",
            credit      = "Credit",
            balance     = "Running Balance",
            reference_id= "Instrument Number",
        ),
        date_formats  = ["%d-%m-%Y", "%d/%m/%Y"],
        fingerprint_cols = ["Value Date", "Particulars", "Debit", "Credit", "Running Balance"],
    ),

    # ── IDFC First Bank ───────────────────────────────────────────────────────
    "idfc": BankProfile(
        bank_name     = "IDFC First Bank",
        columns       = ColumnMap(
            date        = "TRANSACTION DATE",
            description = "DESCRIPTION",
            debit       = "DEBIT",
            credit      = "CREDIT",
            balance     = "BALANCE",
        ),
        date_formats  = ["%d/%m/%Y", "%d-%m-%Y"],
        fingerprint_cols = ["TRANSACTION DATE", "DESCRIPTION", "DEBIT", "CREDIT", "BALANCE"],
    ),
}


# ── Fingerprint → profile key lookup ─────────────────────────────────────────

def detect_bank_profile(columns: list[str]) -> str:
    """
    Given a list of CSV column names (as read from the header row),
    return the best-matching bank profile key.

    Matching logic:
      1. Normalise both the CSV columns and the fingerprint cols to lowercase-stripped.
      2. Count how many fingerprint cols appear in the CSV columns.
      3. Return the profile with the highest match count (≥ 2 matches required).
      4. Fall back to 'generic' if no profile scores ≥ 2.
    """
    normalised = {c.strip().lower() for c in columns}

    best_key   = "generic"
    best_score = 0

    for key, profile in BANK_PROFILES.items():
        if key == "generic":
            continue
        score = sum(
            1 for fp in profile.fingerprint_cols
            if fp.strip().lower() in normalised
        )
        if score > best_score:
            best_score = score
            best_key   = key

    # Require at least 2 matching columns to trust the detection
    return best_key if best_score >= 2 else "generic"
