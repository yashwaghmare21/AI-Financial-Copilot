"""
core/security.py — Complete JWT authentication primitives.

Responsibilities
────────────────
  Password     : bcrypt hashing with configurable rounds, strength validation
  Access JWT   : short-lived HS256 token  (default 60 min)
  Refresh JWT  : long-lived HS256 token   (default 7 days), stored in DB
  Token types  : TokenType enum prevents access tokens being used as refresh tokens
  Blacklist    : in-process set for revoked JTIs (replace with Redis in production)
  Utilities    : token introspection, JTI generation, expiry helpers
"""
from __future__ import annotations

import re
import secrets
import string
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Optional

from jose import ExpiredSignatureError, JWTError, jwt
from passlib.context import CryptContext

from core.config import settings

# ── Password context ──────────────────────────────────────────────────────────
# bcrypt with 12 rounds — good balance of security vs. latency (~250 ms/hash)
pwd_context = CryptContext(
    schemes=["bcrypt"],
    deprecated="auto",
    bcrypt__rounds=12,
)

# ── Token type sentinel ───────────────────────────────────────────────────────
class TokenType(str, Enum):
    ACCESS  = "access"
    REFRESH = "refresh"


# ── In-process JTI blacklist ──────────────────────────────────────────────────
# Stores revoked token IDs. Replace with a Redis SET in production so the
# blacklist survives restarts and is shared across multiple app instances.
_revoked_jtis: set[str] = set()


# ═══════════════════════════════════════════════════════════════════════════════
# Password helpers
# ═══════════════════════════════════════════════════════════════════════════════

def hash_password(password: str) -> str:
    """Return a bcrypt hash of `password`."""
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    """
    Constant-time comparison of `plain` against `hashed`.
    passlib handles timing-safe comparison internally.
    """
    return pwd_context.verify(plain, hashed)


def validate_password_strength(password: str) -> list[str]:
    """
    Returns a list of validation failure messages.
    Empty list means the password passes all checks.

    Rules:
      • At least 8 characters
      • At least 1 uppercase letter
      • At least 1 lowercase letter
      • At least 1 digit
      • At least 1 special character
    """
    errors: list[str] = []
    if len(password) < 8:
        errors.append("Password must be at least 8 characters long.")
    if not re.search(r"[A-Z]", password):
        errors.append("Password must contain at least one uppercase letter.")
    if not re.search(r"[a-z]", password):
        errors.append("Password must contain at least one lowercase letter.")
    if not re.search(r"\d", password):
        errors.append("Password must contain at least one digit.")
    if not re.search(r"[!@#$%^&*()_+\-=\[\]{};':\"\\|,.<>\/?]", password):
        errors.append("Password must contain at least one special character.")
    return errors


def generate_temp_password(length: int = 16) -> str:
    """Generate a cryptographically secure temporary password."""
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*()"
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(length))
        # Ensure it passes our own strength rules
        if not validate_password_strength(pw):
            return pw


# ═══════════════════════════════════════════════════════════════════════════════
# JWT helpers
# ═══════════════════════════════════════════════════════════════════════════════

def _generate_jti() -> str:
    """Generate a unique JWT ID (JTI) used for token revocation."""
    return secrets.token_urlsafe(32)


def _build_token(
    subject: str,
    token_type: TokenType,
    extra_claims: Optional[dict] = None,
    expires_delta: Optional[timedelta] = None,
) -> tuple[str, str, datetime]:
    """
    Core token builder shared by access and refresh token factories.

    Returns
    ───────
    (encoded_jwt, jti, expires_at)
    """
    now    = datetime.now(timezone.utc)
    jti    = _generate_jti()

    if expires_delta is not None:
        expire = now + expires_delta
    elif token_type == TokenType.ACCESS:
        expire = now + timedelta(minutes=settings.access_token_expire_minutes)
    else:
        expire = now + timedelta(days=settings.refresh_token_expire_days)

    payload: dict = {
        "sub":  subject,          # user ID as string
        "type": token_type.value, # "access" | "refresh"
        "jti":  jti,              # unique token ID for revocation
        "iat":  now,              # issued-at
        "exp":  expire,           # expiry
    }
    if extra_claims:
        payload.update(extra_claims)

    encoded = jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)
    return encoded, jti, expire


# ── Access token ──────────────────────────────────────────────────────────────

def create_access_token(
    data: dict,
    expires_delta: Optional[timedelta] = None,
) -> str:
    """
    Create a short-lived access token.

    `data` must contain {"sub": str(user_id)}.
    Additional claims (e.g. {"role": "admin"}) are merged in.
    """
    subject = str(data.pop("sub"))
    encoded, _, _ = _build_token(
        subject=subject,
        token_type=TokenType.ACCESS,
        extra_claims=data,
        expires_delta=expires_delta,
    )
    return encoded


def create_access_token_full(
    user_id: int,
    extra_claims: Optional[dict] = None,
    expires_delta: Optional[timedelta] = None,
) -> tuple[str, str, datetime]:
    """
    Extended variant that also returns the JTI and expiry timestamp.
    Used when you need to store token metadata (e.g. audit logs).

    Returns (token_str, jti, expires_at)
    """
    return _build_token(
        subject=str(user_id),
        token_type=TokenType.ACCESS,
        extra_claims=extra_claims,
        expires_delta=expires_delta,
    )


# ── Refresh token ─────────────────────────────────────────────────────────────

def create_refresh_token(
    user_id: int,
    expires_delta: Optional[timedelta] = None,
) -> tuple[str, str, datetime]:
    """
    Create a long-lived refresh token.

    Returns
    ───────
    (token_str, jti, expires_at)
    The JTI and expiry should be persisted in the refresh_tokens table
    so that rotation and revocation can be enforced.
    """
    return _build_token(
        subject=str(user_id),
        token_type=TokenType.REFRESH,
        expires_delta=expires_delta,
    )


# ── Token decoding & validation ───────────────────────────────────────────────

class TokenError(Exception):
    """Raised when token validation fails with a human-readable reason."""
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def decode_token(token: str, expected_type: TokenType) -> dict:
    """
    Decode and fully validate a JWT.

    Checks performed
    ────────────────
    1. Signature validity
    2. Expiry (jose raises ExpiredSignatureError)
    3. Token type matches `expected_type`
    4. JTI not in the revocation blacklist

    Raises TokenError on any failure.
    Returns the decoded payload dict on success.
    """
    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.algorithm],
        )
    except ExpiredSignatureError:
        raise TokenError("Token has expired.")
    except JWTError:
        raise TokenError("Token signature is invalid.")

    # Enforce token type
    if payload.get("type") != expected_type.value:
        raise TokenError(
            f"Expected a {expected_type.value} token, got {payload.get('type')!r}."
        )

    # Check revocation blacklist
    jti = payload.get("jti")
    if jti and jti in _revoked_jtis:
        raise TokenError("Token has been revoked.")

    return payload


def decode_access_token(token: str) -> Optional[dict]:
    """
    Convenience wrapper — returns payload dict or None (never raises).
    Used by the auth middleware where None triggers a 401.
    """
    try:
        return decode_token(token, TokenType.ACCESS)
    except TokenError:
        return None


def decode_refresh_token(token: str) -> Optional[dict]:
    """Returns refresh token payload or None. Never raises."""
    try:
        return decode_token(token, TokenType.REFRESH)
    except TokenError:
        return None


# ── Token revocation ──────────────────────────────────────────────────────────

def revoke_token_jti(jti: str) -> None:
    """
    Add a JTI to the in-process revocation set.
    In production, write to Redis with TTL matching the token's remaining life.
    """
    _revoked_jtis.add(jti)


def is_jti_revoked(jti: str) -> bool:
    return jti in _revoked_jtis


def revoke_all_user_tokens(user_id: int, active_jtis: list[str]) -> None:
    """
    Revoke all known active tokens for a user (logout-all-devices).
    `active_jtis` should be fetched from the refresh_tokens DB table.
    """
    for jti in active_jtis:
        _revoked_jtis.add(jti)


# ── Introspection helpers ─────────────────────────────────────────────────────

def get_token_expiry(token: str) -> Optional[datetime]:
    """Return the expiry datetime of a token without full validation."""
    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.algorithm],
            options={"verify_exp": False},
        )
        exp = payload.get("exp")
        if exp:
            return datetime.fromtimestamp(exp, tz=timezone.utc)
    except JWTError:
        pass
    return None


def get_token_subject(token: str) -> Optional[str]:
    """Extract the `sub` claim without raising — useful for logging."""
    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.algorithm],
            options={"verify_exp": False},
        )
        return payload.get("sub")
    except JWTError:
        return None
