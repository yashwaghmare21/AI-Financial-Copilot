"""
tests/test_security.py — Unit tests for core/security.py primitives.

Tests password hashing, JWT creation/validation, token types,
revocation, and introspection utilities — all without a database.
"""
from __future__ import annotations
import time
import pytest
from datetime import timedelta
from core.security import (
    TokenType,
    create_access_token,
    create_access_token_full,
    create_refresh_token,
    decode_access_token,
    decode_refresh_token,
    decode_token,
    generate_temp_password,
    get_token_expiry,
    get_token_subject,
    hash_password,
    is_jti_revoked,
    revoke_token_jti,
    TokenError,
    validate_password_strength,
    verify_password,
)


# ═══════════════════════════════════════════════════════════════════════════
# PASSWORD
# ═══════════════════════════════════════════════════════════════════════════

def test_hash_password_produces_bcrypt():
    hashed = hash_password("MyPassword1!")
    assert hashed.startswith("$2b$")


def test_verify_password_correct():
    pw     = "CorrectHorse1!"
    hashed = hash_password(pw)
    assert verify_password(pw, hashed) is True


def test_verify_password_wrong():
    hashed = hash_password("RealPassword1!")
    assert verify_password("WrongPassword1!", hashed) is False


def test_hash_is_deterministically_different():
    """Same password hashed twice should produce different hashes (salt)."""
    pw = "SamePassword1!"
    h1 = hash_password(pw)
    h2 = hash_password(pw)
    assert h1 != h2
    assert verify_password(pw, h1)
    assert verify_password(pw, h2)


class TestPasswordStrength:
    def test_valid_strong_password(self):
        assert validate_password_strength("StrongPass1!") == []

    def test_too_short(self):
        errors = validate_password_strength("Ab1!")
        assert any("8 characters" in e for e in errors)

    def test_no_uppercase(self):
        errors = validate_password_strength("lowercase1!")
        assert any("uppercase" in e for e in errors)

    def test_no_lowercase(self):
        errors = validate_password_strength("UPPERCASE1!")
        assert any("lowercase" in e for e in errors)

    def test_no_digit(self):
        errors = validate_password_strength("NoDigitPass!")
        assert any("digit" in e for e in errors)

    def test_no_special_char(self):
        errors = validate_password_strength("NoSpecial123")
        assert any("special" in e for e in errors)

    def test_multiple_failures(self):
        errors = validate_password_strength("weak")
        assert len(errors) >= 3


def test_generate_temp_password_is_strong():
    pw = generate_temp_password()
    assert len(pw) >= 16
    assert validate_password_strength(pw) == []


def test_generate_temp_password_is_unique():
    passwords = {generate_temp_password() for _ in range(10)}
    assert len(passwords) == 10


# ═══════════════════════════════════════════════════════════════════════════
# ACCESS TOKEN
# ═══════════════════════════════════════════════════════════════════════════

def test_create_and_decode_access_token():
    token   = create_access_token({"sub": "42"})
    payload = decode_access_token(token)
    assert payload is not None
    assert payload["sub"]  == "42"
    assert payload["type"] == TokenType.ACCESS.value


def test_access_token_contains_jti():
    token   = create_access_token({"sub": "1"})
    payload = decode_access_token(token)
    assert "jti" in payload
    assert len(payload["jti"]) > 10


def test_access_token_contains_iat_exp():
    token   = create_access_token({"sub": "1"})
    payload = decode_access_token(token)
    assert "iat" in payload
    assert "exp" in payload
    assert payload["exp"] > payload["iat"]


def test_access_token_custom_expiry():
    token   = create_access_token({"sub": "1"}, expires_delta=timedelta(seconds=5))
    payload = decode_access_token(token)
    assert payload is not None


def test_access_token_expired():
    token   = create_access_token({"sub": "1"}, expires_delta=timedelta(seconds=-1))
    payload = decode_access_token(token)
    assert payload is None


def test_access_token_full_returns_jti_and_expiry():
    token, jti, expires_at = create_access_token_full(user_id=5)
    assert len(token) > 20
    assert len(jti)   > 10
    assert expires_at is not None


def test_access_token_with_extra_claims():
    token   = create_access_token({"sub": "99", "is_admin": True})
    payload = decode_access_token(token)
    assert payload["is_admin"] is True


def test_access_token_tampered_signature():
    token   = create_access_token({"sub": "1"})
    # Tamper with the last character of the signature
    tampered = token[:-4] + "XXXX"
    assert decode_access_token(tampered) is None


# ═══════════════════════════════════════════════════════════════════════════
# REFRESH TOKEN
# ═══════════════════════════════════════════════════════════════════════════

def test_create_and_decode_refresh_token():
    raw, jti, expires_at = create_refresh_token(user_id=7)
    payload = decode_refresh_token(raw)
    assert payload is not None
    assert payload["sub"]  == "7"
    assert payload["type"] == TokenType.REFRESH.value
    assert payload["jti"]  == jti


def test_refresh_token_not_valid_as_access_token():
    """decode_access_token must reject a refresh token (wrong type)."""
    raw, _, _ = create_refresh_token(user_id=3)
    result    = decode_access_token(raw)
    assert result is None


def test_access_token_not_valid_as_refresh_token():
    """decode_refresh_token must reject an access token (wrong type)."""
    token  = create_access_token({"sub": "3"})
    result = decode_refresh_token(token)
    assert result is None


def test_refresh_token_expiry_is_longer_than_access():
    _, _, access_exp  = create_access_token_full(user_id=1)
    _, _, refresh_exp = create_refresh_token(user_id=1)
    assert refresh_exp > access_exp


# ═══════════════════════════════════════════════════════════════════════════
# TOKEN REVOCATION
# ═══════════════════════════════════════════════════════════════════════════

def test_revoke_jti_blocks_access_token():
    token, jti, _ = create_access_token_full(user_id=10)
    assert decode_access_token(token) is not None

    revoke_token_jti(jti)
    assert decode_access_token(token) is None


def test_revoke_jti_blocks_refresh_token():
    raw, jti, _ = create_refresh_token(user_id=11)
    assert decode_refresh_token(raw) is not None

    revoke_token_jti(jti)
    assert decode_refresh_token(raw) is None


def test_is_jti_revoked():
    _, jti, _ = create_access_token_full(user_id=20)
    assert is_jti_revoked(jti) is False

    revoke_token_jti(jti)
    assert is_jti_revoked(jti) is True


def test_unknown_jti_not_revoked():
    assert is_jti_revoked("random-unknown-jti-xyz") is False


# ═══════════════════════════════════════════════════════════════════════════
# DECODE TOKEN (strict)
# ═══════════════════════════════════════════════════════════════════════════

def test_decode_token_raises_on_wrong_type():
    token = create_access_token({"sub": "5"})
    with pytest.raises(TokenError, match="Expected a refresh"):
        decode_token(token, TokenType.REFRESH)


def test_decode_token_raises_on_expired():
    token = create_access_token({"sub": "5"}, expires_delta=timedelta(seconds=-1))
    with pytest.raises(TokenError, match="expired"):
        decode_token(token, TokenType.ACCESS)


def test_decode_token_raises_on_revoked_jti():
    token, jti, _ = create_access_token_full(user_id=99)
    revoke_token_jti(jti)
    with pytest.raises(TokenError, match="revoked"):
        decode_token(token, TokenType.ACCESS)


# ═══════════════════════════════════════════════════════════════════════════
# INTROSPECTION UTILITIES
# ═══════════════════════════════════════════════════════════════════════════

def test_get_token_expiry():
    token = create_access_token({"sub": "1"})
    expiry = get_token_expiry(token)
    assert expiry is not None
    from datetime import timezone
    assert expiry > __import__("datetime").datetime.now(timezone.utc)


def test_get_token_expiry_malformed():
    assert get_token_expiry("not.a.token") is None


def test_get_token_subject():
    token = create_access_token({"sub": "123"})
    assert get_token_subject(token) == "123"


def test_get_token_subject_malformed():
    assert get_token_subject("bad.token") is None


def test_get_token_subject_works_on_expired_token():
    """Subject should be extractable even from an expired token."""
    token = create_access_token({"sub": "77"}, expires_delta=timedelta(seconds=-1))
    assert get_token_subject(token) == "77"
