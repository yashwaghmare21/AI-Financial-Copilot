"""
tests/test_csv_parser.py — Unit tests for services/upload/csv_parser.py

Tests cover:
  - Amount parsing (₹ symbols, commas, parentheses, CR/DR suffixes)
  - Date parsing (multiple formats, dayfirst, ISO 8601)
  - Merchant extraction (UPI, NEFT, POS patterns, fallback)
  - Description cleaning (whitespace, control chars, truncation)
  - Bank profile detection (HDFC, SBI, ICICI, generic)
  - Full CSV parsing for each bank format
  - Edge cases: empty file, bad dates, zero amounts, duplicates
"""
from __future__ import annotations
import io
import pytest
import pandas as pd

from services.upload.csv_parser import (
    CSVParser, _parse_amount, _parse_date, _clean_description,
    _extract_merchant, _detect_encoding, _detect_delimiter, _find_header_row,
)
from services.upload.bank_profiles import detect_bank_profile, BANK_PROFILES


# ════════════════════════════════════════════════════════════════════════════
# _parse_amount
# ════════════════════════════════════════════════════════════════════════════

class TestParseAmount:
    def test_plain_integer(self):
        assert _parse_amount("1200") == 1200.0

    def test_plain_float(self):
        assert _parse_amount("450.50") == 450.50

    def test_rupee_symbol(self):
        assert _parse_amount("₹1200") == 1200.0

    def test_rs_prefix(self):
        assert _parse_amount("Rs. 1200") == 1200.0

    def test_inr_prefix(self):
        assert _parse_amount("INR 5000") == 5000.0

    def test_comma_separator(self):
        assert _parse_amount("1,200.00") == 1200.0

    def test_indian_lakh_notation(self):
        assert _parse_amount("1,20,000.00") == 120000.0

    def test_parentheses_negative(self):
        assert _parse_amount("(649.00)") == 649.0   # stored as positive; caller sets debit

    def test_cr_suffix(self):
        assert _parse_amount("85000.00 CR") == 85000.0

    def test_dr_suffix(self):
        assert _parse_amount("1850.00 DR") == 1850.0

    def test_rupee_with_comma(self):
        assert _parse_amount("₹85,000") == 85000.0

    def test_none_input(self):
        assert _parse_amount(None) is None

    def test_nan_input(self):
        assert _parse_amount(float("nan")) is None

    def test_empty_string(self):
        assert _parse_amount("") is None

    def test_dash_string(self):
        assert _parse_amount("-") is None

    def test_zero(self):
        assert _parse_amount("0") == 0.0

    def test_very_large_amount(self):
        assert _parse_amount("10,00,000.00") == 1000000.0

    def test_whitespace_stripped(self):
        assert _parse_amount("  1200.00  ") == 1200.0


# ════════════════════════════════════════════════════════════════════════════
# _parse_date
# ════════════════════════════════════════════════════════════════════════════

class TestParseDate:
    FORMATS = ["%d/%m/%y", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%Y-%m-%d", "%d %b '%y"]

    def test_iso_format(self):
        result = _parse_date("2024-01-15", self.FORMATS)
        assert result is not None
        assert result.month == 1 and result.day == 15

    def test_ddmmyy_slash(self):
        result = _parse_date("15/01/24", self.FORMATS)
        assert result is not None
        assert result.month == 1

    def test_ddmmyyyy_slash(self):
        result = _parse_date("15/01/2024", self.FORMATS)
        assert result is not None
        assert result.year == 2024

    def test_ddmmyyyy_dash(self):
        result = _parse_date("15-01-2024", self.FORMATS)
        assert result is not None

    def test_sbi_format(self):
        result = _parse_date("15 Jan 2024", self.FORMATS)
        assert result is not None
        assert result.month == 1

    def test_yes_bank_format(self):
        result = _parse_date("15 Jan '24", self.FORMATS)
        assert result is not None

    def test_invalid_date(self):
        result = _parse_date("NOT A DATE", self.FORMATS)
        assert result is None

    def test_none(self):
        assert _parse_date(None, self.FORMATS) is None

    def test_empty(self):
        assert _parse_date("", self.FORMATS) is None


# ════════════════════════════════════════════════════════════════════════════
# _extract_merchant
# ════════════════════════════════════════════════════════════════════════════

class TestExtractMerchant:
    def test_explicit_merchant_used(self):
        assert _extract_merchant("UPI/ZOMATO/123", "Zomato") == "Zomato"

    def test_upi_slash_pattern(self):
        result = _extract_merchant("UPI/ZOMATO/ORDER123/zomato.com", None)
        assert result is not None
        assert "Zomato" in result

    def test_upi_dash_pattern(self):
        result = _extract_merchant("UPI-AMAZON SELLER-123456", None)
        assert result is not None

    def test_neft_pattern(self):
        result = _extract_merchant("NEFT-EMPLOYER TECHNOLOGIES-SAL JAN", None)
        assert result is not None
        assert "Employer" in result or "Technologies" in result

    def test_pos_pattern(self):
        result = _extract_merchant("POS BPCL PETROL PUMP MUMBAI", None)
        assert result is not None

    def test_empty_explicit_merchant_ignored(self):
        result = _extract_merchant("UPI/NETFLIX/MONTHLY", "")
        assert result is not None

    def test_na_explicit_merchant_ignored(self):
        result = _extract_merchant("Zomato Order 450", "N/A")
        assert result is not None


# ════════════════════════════════════════════════════════════════════════════
# _clean_description
# ════════════════════════════════════════════════════════════════════════════

class TestCleanDescription:
    def test_strips_whitespace(self):
        assert _clean_description("  Hello World  ") == "Hello World"

    def test_normalises_multiple_spaces(self):
        assert _clean_description("Hello    World") == "Hello World"

    def test_replaces_tabs(self):
        assert _clean_description("Hello\tWorld") == "Hello World"

    def test_truncates_to_500(self):
        long_str = "A" * 600
        assert len(_clean_description(long_str)) == 500

    def test_removes_control_chars(self):
        result = _clean_description("Hello\x00World\x01")
        assert "\x00" not in result


# ════════════════════════════════════════════════════════════════════════════
# detect_bank_profile
# ════════════════════════════════════════════════════════════════════════════

class TestDetectBankProfile:
    def test_detects_hdfc(self):
        cols = ["Date", "Narration", "Chq./Ref.No.", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"]
        assert detect_bank_profile(cols) == "hdfc"

    def test_detects_sbi(self):
        cols = ["Txn Date", "Value Date", "Description", "Ref No./Cheque No.", "Debit", "Credit", "Balance"]
        assert detect_bank_profile(cols) == "sbi"

    def test_detects_icici(self):
        cols = ["Transaction Date", "Transaction Remarks", "Withdrawal Amount (INR )", "Deposit Amount (INR )"]
        assert detect_bank_profile(cols) == "icici"

    def test_detects_axis(self):
        cols = ["Tran Date", "PARTICULARS", "DR", "CR", "BAL"]
        assert detect_bank_profile(cols) == "axis"

    def test_falls_back_to_generic(self):
        cols = ["unknown_col_1", "unknown_col_2"]
        assert detect_bank_profile(cols) == "generic"

    def test_generic_standard_cols(self):
        cols = ["date", "description", "amount", "transaction_type"]
        assert detect_bank_profile(cols) == "generic"


# ════════════════════════════════════════════════════════════════════════════
# CSVParser — full integration
# ════════════════════════════════════════════════════════════════════════════

class TestCSVParser:
    """Integration tests using actual CSV content."""

    @pytest.fixture
    def parser(self):
        return CSVParser()

    def _csv(self, content: str) -> bytes:
        return content.strip().encode("utf-8")

    def test_generic_format_basic(self, parser):
        csv = self._csv("""
date,description,merchant,amount,transaction_type
2024-01-01,Salary,Employer,85000,credit
2024-01-03,Zomato,Zomato,450,debit
""")
        rows, summary = parser.parse(csv)
        assert summary.parsed_rows == 2
        assert summary.total_credit == 85000.0
        assert summary.total_debit  == 450.0
        assert summary.bank_detected == "Generic / App Native"

    def test_debit_credit_amount_resolution(self, parser):
        csv = self._csv("""
date,description,debit,credit
2024-01-01,Salary,,85000
2024-01-03,Zomato,450,
""")
        rows, summary = parser.parse(csv)
        assert len(rows) == 2
        assert rows[0].transaction_type == "credit"
        assert rows[1].transaction_type == "debit"

    def test_rupee_symbol_in_amount(self, parser):
        csv = self._csv("""
date,description,amount,transaction_type
2024-01-01,Salary,"₹85,000",credit
2024-01-03,Zomato,₹450,debit
""")
        rows, summary = parser.parse(csv)
        assert rows[0].amount == 85000.0
        assert rows[1].amount == 450.0

    def test_hdfc_format(self, parser):
        csv = self._csv("""
Date,Narration,Chq./Ref.No.,Value Dt,Withdrawal Amt.,Deposit Amt.,Closing Balance
01/01/24,NEFT-EMPLOYER-SAL JAN,,01/01/24,,85000.00,185000.00
03/01/24,UPI/ZOMATO/ORDER123,,03/01/24,450.00,,184550.00
05/01/24,UPI/UBER/RIDE789,,05/01/24,180.00,,184370.00
""")
        rows, summary = parser.parse(csv)
        assert summary.bank_detected == "HDFC Bank"
        assert summary.parsed_rows == 3
        assert rows[0].transaction_type == "credit"
        assert rows[1].transaction_type == "debit"

    def test_sbi_format(self, parser):
        csv = self._csv("""
Txn Date,Value Date,Description,Ref No./Cheque No.,Debit,Credit,Balance
01 Jan 2024,01 Jan 2024,By Transfer-Salary,REF001,,85000.00,185000.00
03 Jan 2024,03 Jan 2024,UPI-ZOMATO,UPI123,450.00,,184550.00
""")
        rows, summary = parser.parse(csv)
        assert summary.bank_detected == "State Bank of India"
        assert summary.parsed_rows == 2

    def test_empty_csv(self, parser):
        rows, summary = parser.parse(b"")
        assert len(rows) == 0
        assert summary.parsed_rows == 0
        assert len(summary.parse_errors) > 0

    def test_header_only_csv(self, parser):
        csv = self._csv("date,description,amount,transaction_type")
        rows, summary = parser.parse(csv)
        assert len(rows) == 0

    def test_duplicate_rows_detected(self, parser):
        csv = self._csv("""
date,description,amount,transaction_type
2024-01-01,Zomato,450,debit
2024-01-01,Zomato,450,debit
2024-01-01,Zomato,450,debit
""")
        rows, summary = parser.parse(csv)
        assert summary.parsed_rows == 1
        assert summary.duplicate_rows == 2

    def test_bad_date_skipped_with_error(self, parser):
        csv = self._csv("""
date,description,amount,transaction_type
NOT_A_DATE,Zomato,450,debit
2024-01-01,Swiggy,320,debit
""")
        rows, summary = parser.parse(csv)
        assert summary.parsed_rows == 1
        assert summary.skipped_rows == 1
        assert any("date" in e["reason"].lower() or "Unparseable" in e["reason"] for e in summary.parse_errors)

    def test_zero_amount_skipped(self, parser):
        csv = self._csv("""
date,description,amount,transaction_type
2024-01-01,Zero Payment,0,debit
2024-01-02,Zomato,450,debit
""")
        rows, summary = parser.parse(csv)
        assert summary.parsed_rows == 1

    def test_balance_column_parsed(self, parser):
        csv = self._csv("""
date,description,amount,transaction_type,balance_after
2024-01-01,Salary,85000,credit,185000.00
2024-01-03,Zomato,450,debit,184550.00
""")
        rows, summary = parser.parse(csv)
        assert rows[0].balance_after == 185000.0
        assert rows[1].balance_after == 184550.0

    def test_reference_id_captured(self, parser):
        csv = self._csv("""
date,description,amount,transaction_type,reference_id
2024-01-01,Salary,85000,credit,SAL-JAN-2024
""")
        rows, _ = parser.parse(csv)
        assert rows[0].reference_id == "SAL-JAN-2024"

    def test_category_from_csv_preserved(self, parser):
        csv = self._csv("""
date,description,amount,transaction_type,category
2024-01-01,Salary,85000,credit,Transfers
2024-01-03,Unknown Merchant,450,debit,Shopping
""")
        rows, _ = parser.parse(csv)
        assert rows[0].category == "Transfers"
        assert rows[1].category == "Shopping"

    def test_latin1_encoding(self, parser):
        csv_text  = "date,description,amount,transaction_type\n2024-01-01,Café Order,350,debit"
        raw_bytes = csv_text.encode("latin-1")
        rows, summary = parser.parse(raw_bytes)
        assert summary.parsed_rows == 1

    def test_semicolon_delimiter(self, parser):
        csv = "date;description;amount;transaction_type\n2024-01-01;Salary;85000;credit".encode()
        rows, summary = parser.parse(csv)
        assert summary.parsed_rows == 1
        assert rows[0].amount == 85000.0

    def test_date_range_in_summary(self, parser):
        csv = self._csv("""
date,description,amount,transaction_type
2024-01-01,Salary,85000,credit
2024-03-31,Zomato,450,debit
""")
        _, summary = parser.parse(csv)
        assert summary.date_range is not None
        assert summary.date_range[0] == "2024-01-01"
        assert summary.date_range[1] == "2024-03-31"

    def test_junk_header_rows_skipped(self, parser):
        csv = self._csv("""
HDFC Bank Statement
Account Number: XXXX1234
Period: Jan 2024 to Mar 2024

Date,Narration,Chq./Ref.No.,Value Dt,Withdrawal Amt.,Deposit Amt.,Closing Balance
01/01/24,SALARY,,01/01/24,,85000.00,185000.00
03/01/24,UPI/ZOMATO,,03/01/24,450.00,,184550.00
""")
        rows, summary = parser.parse(csv)
        # Should skip the junk rows and find the real header
        assert summary.parsed_rows >= 1

    def test_merchant_extracted_from_upi_desc(self, parser):
        csv = self._csv("""
date,description,amount,transaction_type
2024-01-01,UPI/ZOMATO/ORDER123/zomato@icici,450,debit
""")
        rows, _ = parser.parse(csv)
        assert rows[0].merchant is not None
        assert "Zomato" in rows[0].merchant

    def test_large_file_performance(self, parser):
        """Parser should handle 1000 rows within a reasonable time."""
        import time
        lines = ["date,description,amount,transaction_type"]
        for i in range(1000):
            lines.append(f"2024-01-{(i % 28) + 1:02d},Transaction {i},100.00,debit")
        csv = "\n".join(lines).encode()

        start = time.monotonic()
        rows, summary = parser.parse(csv)
        elapsed = time.monotonic() - start

        assert summary.parsed_rows > 0
        assert elapsed < 10.0   # generous upper bound


# ════════════════════════════════════════════════════════════════════════════
# Bank profile sample files
# ════════════════════════════════════════════════════════════════════════════

class TestBankSampleFiles:
    """Parse the sample CSV files in datasets/bank_samples/."""

    @pytest.fixture
    def parser(self):
        return CSVParser()

    def _load(self, filename: str) -> bytes:
        import os
        path = os.path.join(
            os.path.dirname(__file__),
            "..", "..", "datasets", "bank_samples", filename,
        )
        with open(path, "rb") as f:
            return f.read()

    def test_hdfc_sample(self, parser):
        raw = self._load("hdfc_sample.csv")
        rows, summary = parser.parse(raw, "hdfc_sample.csv")
        assert summary.bank_detected == "HDFC Bank"
        assert summary.parsed_rows >= 10
        assert summary.total_debit > 0
        assert summary.total_credit > 0

    def test_sbi_sample(self, parser):
        raw = self._load("sbi_sample.csv")
        rows, summary = parser.parse(raw, "sbi_sample.csv")
        assert summary.bank_detected == "State Bank of India"
        assert summary.parsed_rows >= 8

    def test_icici_sample(self, parser):
        raw = self._load("icici_sample.csv")
        rows, summary = parser.parse(raw, "icici_sample.csv")
        assert summary.bank_detected == "ICICI Bank"
        assert summary.parsed_rows >= 8

    def test_generic_sample(self, parser):
        raw = self._load("generic_sample.csv")
        rows, summary = parser.parse(raw, "generic_sample.csv")
        assert summary.bank_detected == "Generic / App Native"
        assert summary.parsed_rows >= 20

    def test_edge_cases_sample(self, parser):
        raw = self._load("edge_cases.csv")
        rows, summary = parser.parse(raw, "edge_cases.csv")
        # Should skip the bad rows and parse the good ones
        assert summary.skipped_rows > 0
        assert summary.parsed_rows > 0
        # Amount with ₹ and commas should parse correctly
        good_amounts = [r.amount for r in rows]
        assert 85000.0 in good_amounts
