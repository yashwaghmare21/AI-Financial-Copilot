"""
services/upload/csv_parser.py — Pandas-powered bank statement CSV parser.

Pipeline
────────
  1. Detect encoding (UTF-8 → Latin-1 → CP1252 fallback)
  2. Sniff delimiter (comma, semicolon, pipe, tab)
  3. Strip junk header rows (bank logos, account info blurbs)
  4. Detect bank profile from column names
  5. Rename columns to canonical names
  6. Parse dates (multiple format attempts)
  7. Parse amounts (strip currency symbols, handle comma-separators)
  8. Infer debit/credit from sign or separate columns
  9. Extract merchant name heuristically from description
 10. Return list[ParsedRow] + ParseSummary

All errors are collected per-row — parsing continues on bad rows.
"""
from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Optional

import pandas as pd

from services.upload.bank_profiles import (
    BankProfile, BANK_PROFILES, ColumnMap, detect_bank_profile,
)


# ── Data classes ──────────────────────────────────────────────────────────────

@dataclass
class ParsedRow:
    """One successfully parsed transaction row, ready for DB insertion."""
    date:         pd.Timestamp
    description:  str
    merchant:     Optional[str]
    amount:       float
    transaction_type: str           # "debit" | "credit"
    balance_after:    Optional[float]
    reference_id:     Optional[str]
    category:         Optional[str]
    currency:         str
    row_number:       int            # original CSV row number (for error reporting)


@dataclass
class ParseSummary:
    """Returned alongside parsed rows to give callers full visibility."""
    bank_detected:    str
    total_rows:       int
    parsed_rows:      int
    skipped_rows:     int
    duplicate_rows:   int
    parse_errors:     list[dict]     # [{row: int, reason: str}]
    date_range:       Optional[tuple[str, str]]   # (earliest, latest)
    total_debit:      float
    total_credit:     float
    currencies_found: list[str]


# ── Amount parsing ─────────────────────────────────────────────────────────────

_CURRENCY_SYMBOLS = re.compile(
    r"[₹$€£¥₩₣₦₴฿₱\s]|Rs\.?|INR|USD|EUR|GBP",
    re.IGNORECASE,
)
_COMMA_GROUPS = re.compile(r"(?<=\d),(?=\d{3})")


def _parse_amount(raw: object) -> Optional[float]:
    """
    Parse an amount string that may contain:
      • Currency symbols:  ₹1,200.00 / Rs. 500 / INR 1200
      • Comma separators:  1,200.00 / 1,20,000.00 (Indian lakh notation)
      • Parentheses negatives:  (1200.00)
      • Trailing CR/DR labels:  1200.00 CR
    Returns None if the value is empty / unparseable.
    """
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return None

    s = str(raw).strip()
    if not s or s in ("-", ".", "N/A", "nil", "null", ""):
        return None

    # Parentheses = negative:  (1200.00) → -1200.00
    is_negative = s.startswith("(") and s.endswith(")")
    s = s.strip("()")

    # Remove trailing CR/DR labels
    s = re.sub(r"\s*(CR|DR|Dr|Cr)\.?$", "", s, flags=re.IGNORECASE).strip()

    # Remove currency symbols and whitespace
    s = _CURRENCY_SYMBOLS.sub("", s).strip()

    # Remove Indian comma-group separators  (1,20,000 → 120000)
    s = s.replace(",", "")

    try:
        value = float(s)
        return -value if is_negative else value
    except ValueError:
        return None


# ── Date parsing ──────────────────────────────────────────────────────────────

def _parse_date(raw: object, formats: list[str]) -> Optional[pd.Timestamp]:
    """Try each date format in order; return first success or None."""
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return None
    s = str(raw).strip()
    if not s:
        return None

    # Try pandas' automatic parser first (handles ISO 8601, most common formats)
    try:
        return pd.to_datetime(s, dayfirst=True)
    except (ValueError, TypeError):
        pass

    for fmt in formats:
        try:
            return pd.to_datetime(s, format=fmt)
        except (ValueError, TypeError):
            continue

    return None


# ── Description cleaning ──────────────────────────────────────────────────────

_UPI_PATTERN    = re.compile(r"upi[-/]?\w+", re.IGNORECASE)
_REF_PATTERN    = re.compile(r"\b(ref|txn|tran|utr|imps|neft|rtgs)[#\-/:]?\w+", re.IGNORECASE)
_ACCT_PATTERN   = re.compile(r"\b\d{4,}\b")   # long number sequences (account numbers)


def _clean_description(raw: str) -> str:
    """Normalise whitespace, remove control characters, trim to 500 chars."""
    # Normalise unicode to NFC form
    s = unicodedata.normalize("NFC", raw)
    # Replace tabs/newlines/multiple spaces with single space
    s = re.sub(r"\s+", " ", s)
    # Remove non-printable characters
    s = re.sub(r"[^\x20-\x7E₹]", " ", s)
    return s.strip()[:500]


def _extract_merchant(description: str, explicit_merchant: Optional[str]) -> Optional[str]:
    """
    Extract a short merchant name from the transaction description.

    Priority:
    1. Use explicit_merchant column if present and non-empty
    2. Extract from UPI/IMPS patterns:  UPI/ZOMATO/1234  →  Zomato
    3. Extract from NEFT/IMPS payee:    NEFT-ZOMATO TECHNOLOGIES →  Zomato Technologies
    4. First 2–3 capitalised words (title-cased nouns)
    5. Return None
    """
    if explicit_merchant:
        clean = explicit_merchant.strip()
        if clean and clean.lower() not in ("", "n/a", "na", "nil"):
            return clean[:255]

    desc = description.upper()

    # UPI pattern: UPI/payee/ref  or  UPI-payee-ref
    upi_match = re.search(r"UPI[/\-]([A-Z0-9 &]{2,40}?)(?:[/\-@]|$)", desc)
    if upi_match:
        candidate = upi_match.group(1).strip().title()
        if len(candidate) >= 2:
            return candidate[:255]

    # NEFT/IMPS pattern: NEFT-PAYEE NAME-ref
    neft_match = re.search(
        r"(?:NEFT|IMPS|RTGS)[/\-]([A-Z][A-Z0-9 &]{2,40}?)(?:[/\-]|$)", desc
    )
    if neft_match:
        candidate = neft_match.group(1).strip().title()
        if len(candidate) >= 2:
            return candidate[:255]

    # POS/ATM pattern
    pos_match = re.search(r"(?:POS|ATM)[/\- ]+([A-Z][A-Z0-9 ]{2,30})", desc)
    if pos_match:
        return pos_match.group(1).strip().title()[:255]

    # Fall back: first run of 2-3 capitalised words from original description
    words = description.split()
    caps_words = [w for w in words if w and w[0].isupper() and len(w) > 2]
    if caps_words:
        return " ".join(caps_words[:3])[:255]

    return None


# ── Encoding / delimiter detection ───────────────────────────────────────────

def _detect_encoding(raw_bytes: bytes) -> str:
    """Try encodings in order and return the first that successfully decodes."""
    for enc in ("utf-8-sig", "utf-8", "latin-1", "cp1252", "iso-8859-1"):
        try:
            raw_bytes.decode(enc)
            return enc
        except (UnicodeDecodeError, LookupError):
            continue
    return "latin-1"   # last resort


def _detect_delimiter(text: str) -> str:
    """Sniff the delimiter from the first few lines."""
    sample = "\n".join(text.splitlines()[:5])
    for delim in (",", ";", "|", "\t"):
        if delim in sample:
            # Quick sanity: at least 2 occurrences on first line
            if sample.splitlines()[0].count(delim) >= 1:
                return delim
    return ","


def _find_header_row(lines: list[str], delimiter: str) -> int:
    """
    Find the row index that looks like a real header (most columns, all strings).
    Banks often put account info in the first few rows before the column header.
    """
    best_idx   = 0
    best_count = 0
    for i, line in enumerate(lines[:15]):
        parts = [p.strip() for p in line.split(delimiter) if p.strip()]
        # Header rows tend to have multiple text fields and no large numbers
        is_text_row = all(not re.match(r"^\d{6,}$", p) for p in parts)
        if is_text_row and len(parts) > best_count:
            best_count = len(parts)
            best_idx   = i
    return best_idx


# ── Main parser ───────────────────────────────────────────────────────────────

class CSVParser:
    """
    Stateless parser. Call parse(raw_bytes, filename) and receive
    (list[ParsedRow], ParseSummary).
    """

    def parse(
        self,
        raw_bytes: bytes,
        filename:  str = "upload.csv",
    ) -> tuple[list[ParsedRow], ParseSummary]:
        """
        Full parsing pipeline. Never raises — all errors are captured in ParseSummary.
        """
        errors:     list[dict] = []
        parsed:     list[ParsedRow] = []
        duplicates: set[str]  = set()

        # ── 1. Decode ─────────────────────────────────────────────────────────
        encoding = _detect_encoding(raw_bytes)
        try:
            text = raw_bytes.decode(encoding)
        except Exception as e:
            return [], ParseSummary(
                bank_detected="unknown", total_rows=0, parsed_rows=0,
                skipped_rows=0, duplicate_rows=0, parse_errors=[{"row": 0, "reason": str(e)}],
                date_range=None, total_debit=0, total_credit=0, currencies_found=[],
            )

        # ── 2. Detect delimiter ───────────────────────────────────────────────
        delimiter = _detect_delimiter(text)

        # ── 3. Find real header row ───────────────────────────────────────────
        lines      = text.splitlines()
        header_idx = _find_header_row(lines, delimiter)
        clean_text = "\n".join(lines[header_idx:])

        # ── 4. Load into DataFrame ────────────────────────────────────────────
        try:
            df = pd.read_csv(
                io.StringIO(clean_text),
                sep=delimiter,
                dtype=str,          # keep everything as string; we parse ourselves
                skipinitialspace=True,
                na_values=["", "N/A", "nil", "null", "NULL", "-"],
                keep_default_na=False,
            )
        except Exception as e:
            return [], ParseSummary(
                bank_detected="unknown", total_rows=0, parsed_rows=0,
                skipped_rows=0, duplicate_rows=0, parse_errors=[{"row": 0, "reason": f"CSV read error: {e}"}],
                date_range=None, total_debit=0, total_credit=0, currencies_found=[],
            )

        # Strip whitespace from column names
        df.columns = [str(c).strip() for c in df.columns]

        # ── 5. Drop fully empty rows ──────────────────────────────────────────
        df = df.dropna(how="all").reset_index(drop=True)
        total_rows = len(df)

        if total_rows == 0:
            return [], ParseSummary(
                bank_detected="unknown", total_rows=0, parsed_rows=0,
                skipped_rows=0, duplicate_rows=0, parse_errors=[{"row": 0, "reason": "CSV file is empty."}],
                date_range=None, total_debit=0, total_credit=0, currencies_found=[],
            )

        # ── 6. Detect bank profile ────────────────────────────────────────────
        profile_key = detect_bank_profile(df.columns.tolist())
        profile     = BANK_PROFILES[profile_key]

        # ── 7. Rename to canonical column names ───────────────────────────────
        df = self._canonicalise(df, profile.columns)

        # ── 8. Parse rows ─────────────────────────────────────────────────────
        skipped = 0

        for idx, row in df.iterrows():
            row_num = idx + header_idx + 2   # human-readable row number

            # ── Date ──────────────────────────────────────────────────────────
            raw_date = row.get("date")
            parsed_date = _parse_date(raw_date, profile.date_formats)
            if parsed_date is None:
                errors.append({"row": row_num, "reason": f"Unparseable date: {raw_date!r}"})
                skipped += 1
                continue

            # ── Description ───────────────────────────────────────────────────
            raw_desc = row.get("description", "")
            if not raw_desc or (isinstance(raw_desc, float) and pd.isna(raw_desc)):
                errors.append({"row": row_num, "reason": "Empty description."})
                skipped += 1
                continue
            description = _clean_description(str(raw_desc))

            # ── Amount + transaction type ──────────────────────────────────────
            debit_amt  = _parse_amount(row.get("debit"))
            credit_amt = _parse_amount(row.get("credit"))
            single_amt = _parse_amount(row.get("amount"))

            amount, txn_type = self._resolve_amount(
                debit_amt, credit_amt, single_amt, profile
            )

            if amount is None or amount <= 0:
                errors.append({"row": row_num, "reason": f"Invalid amount: debit={debit_amt} credit={credit_amt} amount={single_amt}"})
                skipped += 1
                continue

            # ── Balance ───────────────────────────────────────────────────────
            balance = _parse_amount(row.get("balance_after"))

            # ── Merchant ──────────────────────────────────────────────────────
            explicit_merchant = row.get("merchant")
            if explicit_merchant and isinstance(explicit_merchant, float) and pd.isna(explicit_merchant):
                explicit_merchant = None
            merchant = _extract_merchant(description, explicit_merchant)

            # ── Category (if CSV provides it) ─────────────────────────────────
            raw_cat  = row.get("category")
            category = str(raw_cat).strip() if raw_cat and not (isinstance(raw_cat, float) and pd.isna(raw_cat)) else None

            # ── Reference ID ──────────────────────────────────────────────────
            raw_ref      = row.get("reference_id")
            reference_id = str(raw_ref).strip()[:100] if raw_ref and not (isinstance(raw_ref, float) and pd.isna(raw_ref)) else None

            # ── Deduplication fingerprint ─────────────────────────────────────
            fingerprint = f"{parsed_date.date()}|{amount}|{txn_type}|{description[:50]}"
            if fingerprint in duplicates:
                errors.append({"row": row_num, "reason": f"Duplicate row: {fingerprint}"})
                skipped += 1
                continue
            duplicates.add(fingerprint)

            parsed.append(ParsedRow(
                date             = parsed_date,
                description      = description,
                merchant         = merchant,
                amount           = round(amount, 2),
                transaction_type = txn_type,
                balance_after    = round(balance, 2) if balance is not None else None,
                reference_id     = reference_id,
                category         = category,
                currency         = profile.currency,
                row_number       = row_num,
            ))

        # ── 9. Build summary ──────────────────────────────────────────────────
        total_debit  = sum(r.amount for r in parsed if r.transaction_type == "debit")
        total_credit = sum(r.amount for r in parsed if r.transaction_type == "credit")

        dates = [r.date for r in parsed]
        date_range = (
            (str(min(dates).date()), str(max(dates).date())) if dates else None
        )

        dup_count = sum(
            1 for e in errors if "Duplicate" in e.get("reason", "")
        )

        summary = ParseSummary(
            bank_detected  = profile.bank_name,
            total_rows     = total_rows,
            parsed_rows    = len(parsed),
            skipped_rows   = skipped,
            duplicate_rows = dup_count,
            parse_errors   = errors,
            date_range     = date_range,
            total_debit    = round(total_debit, 2),
            total_credit   = round(total_credit, 2),
            currencies_found = [profile.currency],
        )

        return parsed, summary

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _canonicalise(self, df: pd.DataFrame, col_map: ColumnMap) -> pd.DataFrame:
        """
        Rename the bank's column names to our canonical set.
        Handles list[str] column specs (tries each until one is found).
        """
        rename: dict[str, str] = {}

        def _find(spec: str | list[str] | None) -> Optional[str]:
            if spec is None:
                return None
            cols = [spec] if isinstance(spec, str) else spec
            for c in cols:
                # Case-insensitive match
                matched = next(
                    (col for col in df.columns if col.strip().lower() == c.strip().lower()),
                    None,
                )
                if matched:
                    return matched
            return None

        mapping = {
            "date":         col_map.date,
            "description":  col_map.description,
            "amount":       col_map.amount,
            "debit":        col_map.debit,
            "credit":       col_map.credit,
            "balance_after":col_map.balance,
            "merchant":     col_map.merchant,
            "reference_id": col_map.reference_id,
            "category":     col_map.category,
        }

        for canonical, spec in mapping.items():
            original = _find(spec)
            if original and original != canonical:
                rename[original] = canonical

        df = df.rename(columns=rename)

        # Ensure all canonical columns exist (fill with NaN if absent)
        for canonical in mapping:
            if canonical not in df.columns:
                df[canonical] = pd.NA

        return df

    def _resolve_amount(
        self,
        debit:   Optional[float],
        credit:  Optional[float],
        single:  Optional[float],
        profile: BankProfile,
    ) -> tuple[Optional[float], str]:
        """
        Determine (amount, "debit"|"credit") from the available columns.

        Cases:
          A. Separate debit/credit columns (most Indian banks)
          B. Single signed column: negative = debit, positive = credit
          C. Single signed column: positive = debit (profile.debit_is_negative=True)
        """
        # Case A: separate columns
        if debit is not None and debit > 0:
            return debit, "debit"
        if credit is not None and credit > 0:
            return credit, "credit"

        # Case B / C: single amount column
        if single is not None:
            if profile.debit_is_negative:
                # Negative values are debits
                if single < 0:
                    return abs(single), "debit"
                return single, "credit"
            else:
                # Positive = credit, negative = debit
                if single < 0:
                    return abs(single), "debit"
                if single > 0:
                    return single, "credit"

        return None, "debit"
