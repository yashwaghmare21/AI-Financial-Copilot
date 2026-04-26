"""
api/routes/auth.py — Complete JWT authentication system.

Routes
──────
POST /api/auth/signup                  Register + issue access + refresh tokens
POST /api/auth/login                   Authenticate + issue tokens
POST /api/auth/refresh                 Exchange refresh token for new access token
POST /api/auth/logout                  Revoke current refresh token
POST /api/auth/logout-all              Revoke ALL refresh tokens (all devices)
GET  /api/auth/me                      Current user profile
PATCH /api/auth/me                     Update profile fields
POST /api/auth/change-password         Change password (requires current password)
POST /api/auth/forgot-password         "Request" a password reset token
POST /api/auth/reset-password          Reset password using the token
POST /api/auth/verify-email            Verify email using the one-time token
GET  /api/auth/sessions                List active sessions (refresh tokens)
DELETE /api/auth/sessions/:id          Revoke a specific session
POST /api/auth/deactivate              Soft-delete own account
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional
from typing import Annotated
from typing import TYPE_CHECKING

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.middleware.auth import (
    RateLimiter, get_admin_user, get_current_user, get_optional_user,
)
from core.security import (
    TokenType, create_access_token_full, create_refresh_token,
    decode_refresh_token, decode_token, hash_password,
    revoke_token_jti, validate_password_strength, verify_password,
)
from core.config import settings
from db.session import get_db
from models.user import User
from models.refresh_token import RefreshToken
from models.login_attempt import LoginAttempt
from models.schemas import (
    MessageResponse, TokenResponse, UserLogin, UserProfile,
    UserProfileUpdate, UserSignup,
)

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

# Auth-specific rate limiters
_login_limiter  = RateLimiter(max_calls=10, window_seconds=60)   # 10 attempts/min/IP
_signup_limiter = RateLimiter(max_calls=5,  window_seconds=300)  # 5 signups/5min/IP
_reset_limiter  = RateLimiter(max_calls=3,  window_seconds=300)  # 3 resets/5min/IP


# ════════════════════════════════════════════════════════════════════════════
# "Request" / Response schemas (auth-specific)
# ════════════════════════════════════════════════════════════════════════════

class TokenPairResponse(BaseModel):
    """Returned on login and signup — includes both token types."""
    access_token:  str
    refresh_token: str
    token_type:    str = "bearer"
    expires_in:    int              # access token TTL in seconds
    user_id:       int
    username:      str


class RefreshRequest(BaseModel):
    refresh_token: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token:        str
    new_password: str = Field(min_length=8, max_length=128)


class VerifyEmailRequest(BaseModel):
    token: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password:     str = Field(min_length=8, max_length=128)


class SessionOut(BaseModel):
    id:           int
    device_label: Optional[str]
    ip_address:   Optional[str]
    created_at:   datetime
    last_used_at: Optional[datetime]
    expires_at:   datetime
    is_current:   bool = False

    class Config:
        from_attributes = True


# ════════════════════════════════════════════════════════════════════════════
# Internal helpers
# ════════════════════════════════════════════════════════════════════════════

def _extract_device_label(request: Optional[Request]) -> str:
    """Parse a human-readable device label from the User-Agent header."""
    ua = request.headers.get("User-Agent", "")
    if not ua:
        return "Unknown device"
    # Very simple UA parsing — production should use ua-parser library
    if "Mobile" in ua or "Android" in ua or "iPhone" in ua:
        return f"Mobile — {ua[:60]}"
    return f"Desktop — {ua[:60]}"


def _client_ip(request: Optional[Request]) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def _record_attempt(
    db: AsyncSession,
    email: str,
    ip: str,
    ua: str,
    success: bool,
    reason: Optional[str] = None,
) -> None:
    """Persist a login attempt row for audit + rate-limit analysis."""
    db.add(LoginAttempt(
        email=email,
        ip_address=ip,
        user_agent=ua,
        success=success,
        failure_reason=reason,
    ))


async def _count_recent_failures(
    db: AsyncSession, email: str, window_minutes: int
) -> int:
    """Count failed login attempts for an email in the past N minutes."""
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)
    result = await db.execute(
        select(func.count(LoginAttempt.id)).where(
            and_(
                LoginAttempt.email      == email,
                LoginAttempt.success    == False,
                LoginAttempt.attempted_at >= cutoff,
            )
        )
    )
    return result.scalar_one()


async def _persist_refresh_token(
    db: AsyncSession,
    user_id: int,
    raw_token: str,
    jti: str,
    expires_at: datetime,
    request: Optional[Request],
) -> RefreshToken:
    """Store a new refresh token row in the database."""
    rt = RefreshToken(
        user_id      = user_id,
        jti          = jti,
        token_hash   = RefreshToken.hash_token(raw_token),
        user_agent   = request.headers.get("User-Agent") if request else None  ,
        ip_address   = _client_ip(request),
        device_label = _extract_device_label(request),
        expires_at   = expires_at,
    )
    db.add(rt)
    await db.flush()
    return rt


async def _issue_token_pair(
    user: User,
    db: AsyncSession,
    request: Optional[Request],
) -> TokenPairResponse:
    """Create an access + refresh token pair, persist the refresh token."""
    # Access token
    access_token, _, _ = create_access_token_full(
        user_id=user.id,
        extra_claims={"is_admin": user.is_admin},
    )

    # Refresh token
    raw_refresh, jti, expires_at = create_refresh_token(user_id=user.id)

    await _persist_refresh_token(db, user.id, raw_refresh, jti, expires_at, request)

    return TokenPairResponse(
        access_token  = access_token,
        refresh_token = raw_refresh,
        token_type    = "bearer",
        expires_in    = settings.access_token_expire_minutes * 60,
        user_id       = user.id,
        username      = user.username,
    )


# ════════════════════════════════════════════════════════════════════════════
# SIGNUP
# ════════════════════════════════════════════════════════════════════════════

@router.post(
    "/signup",
    response_model=TokenPairResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_signup_limiter)],
)
async def signup(
    payload: UserSignup,
    db: AsyncSession = Depends(get_db),
    request = None,   # ✅ move to end + default
):
    """
    Register a new user account.

    - Validates password strength
    - Checks for duplicate email / username
    - Hashes password with bcrypt (12 rounds)
    - Returns access token + refresh token pair
    - Generates an email verification token (real apps would send an email)
    """
    # Password strength check
    strength_errors = validate_password_strength(payload.password)
    if strength_errors:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "Password too weak.", "errors": strength_errors},
        )

    # Duplicate check
    existing = await db.execute(
        select(User).where(
            (User.email == payload.email) | (User.username == payload.username)
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email or username is already registered.",
        )

    # Generate email verification token
    email_token = secrets.token_urlsafe(32)

    user = User(
        email               = payload.email,
        username            = payload.username,
        hashed_password     = hash_password(payload.password),
        full_name           = payload.full_name,
        monthly_income      = payload.monthly_income,
        currency            = payload.currency,
        savings_goal        = payload.savings_goal,
        timezone            = payload.timezone,
        email_verify_token  = email_token,
        is_verified         = False,   # requires email verification
    )
    db.add(user)
    await db.flush()   # populate user.id

    # In a real app, dispatch an email with the verification link here
    # e.g. await email_service.send_verification(user.email, email_token)

    return await _issue_token_pair(user, db, request)


# ════════════════════════════════════════════════════════════════════════════
# LOGIN
# ════════════════════════════════════════════════════════════════════════════

@router.post(
    "/login",
    response_model=TokenPairResponse,
    dependencies=[Depends(_login_limiter)],
)
async def login(
    payload: UserLogin,
    request= None,
    db:      AsyncSession = Depends(get_db),
):
    """
    Authenticate with email + password.

    Security measures:
    - Rate limited: 10 attempts per minute per IP
    - Account lockout: after N consecutive failures (config: max_login_attempts)
    - Every attempt (pass + fail) is recorded in login_attempts table
    - Successful login resets failed_login_count and records last_login_at
    """
    ip = _client_ip(request)
    ua = request.headers.get("User-Agent", "")

    # Look up user
    result = await db.execute(select(User).where(User.email == payload.email))
    user   = result.scalar_one_or_none()

    # Check account lock (based on lockout timestamp, not attempt count)
    if user and user.is_locked:
        await _record_attempt(db, payload.email, ip, ua, False, "locked_out")
        unlock_in = int((user.locked_until - datetime.now(timezone.utc)).total_seconds() / 60) + 1
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Account temporarily locked. Try again in {unlock_in} minute(s).",
            headers={"Retry-After": str(unlock_in * 60)},
        )

    # Validate credentials (use a dummy verify if user not found to prevent timing oracle)
    dummy_hash = hash_password("dummy_constant_for_timing_safety")
    password_ok = verify_password(
        payload.password,
        user.hashed_password if user else dummy_hash,
    )

    if not user or not password_ok:
        if user:
            user.failed_login_count += 1
            # Apply lockout if threshold exceeded
            if user.failed_login_count >= settings.max_login_attempts:
                user.locked_until      = datetime.now(timezone.utc) + timedelta(
                    minutes=settings.login_lockout_minutes
                )
                user.failed_login_count = 0
                await _record_attempt(db, payload.email, ip, ua, False, "locked_out")
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=(
                        f"Too many failed attempts. Account locked for "
                        f"{settings.login_lockout_minutes} minutes."
                    ),
                    headers={"Retry-After": str(settings.login_lockout_minutes * 60)},
                )
        await _record_attempt(db, payload.email, ip, ua, False, "invalid_credentials")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user.is_active:
        await _record_attempt(db, payload.email, ip, ua, False, "account_disabled")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has been deactivated. Contact support.",
        )

    # Successful login — reset counters
    user.failed_login_count = 0
    user.locked_until       = None
    user.last_login_at      = datetime.now(timezone.utc)

    await _record_attempt(db, payload.email, ip, ua, True)
    return await _issue_token_pair(user, db, request)


# ════════════════════════════════════════════════════════════════════════════
# TOKEN REFRESH
# ════════════════════════════════════════════════════════════════════════════

@router.post("/refresh", response_model=TokenPairResponse)
async def refresh_access_token(
    payload: RefreshRequest,
    request: Optional[Request] = None,
    db:      AsyncSession = Depends(get_db),
):
    """
    Exchange a valid refresh token for a new access + refresh token pair.

    Implements refresh token rotation:
    - Old refresh token is revoked immediately
    - A brand-new refresh token is issued
    - If the old token was already revoked, all sessions are revoked
      (signals token theft / replay attack)
    """
    decoded = decode_refresh_token(payload.refresh_token)
    if decoded is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token.",
        )

    jti    = decoded.get("jti")
    sub    = decoded.get("sub")

    # Look up in DB
    rt_result = await db.execute(
        select(RefreshToken).where(RefreshToken.jti == jti)
    )
    rt = rt_result.scalar_one_or_none()

    if rt is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token not found.",
        )

    # Detect token reuse — the token was already rotated
    if rt.is_revoked:
        # Possible token theft — revoke ALL sessions for this user
        all_rt_result = await db.execute(
            select(RefreshToken).where(
                and_(RefreshToken.user_id == rt.user_id, RefreshToken.is_revoked == False)
            )
        )
        for active_rt in all_rt_result.scalars().all():
            active_rt.revoke("token_reuse_detected")
            revoke_token_jti(active_rt.jti)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token reuse detected. All sessions have been revoked.",
        )

    # Load user
    user_result = await db.execute(select(User).where(User.id == int(sub)))
    user        = user_result.scalar_one_or_none()

    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or account deactivated.",
        )

    # Rotate: revoke old, issue new
    rt.revoke("rotation")
    revoke_token_jti(jti)
    rt.touch()

    return await _issue_token_pair(user, db, request)


# ════════════════════════════════════════════════════════════════════════════
# LOGOUT
# ════════════════════════════════════════════════════════════════════════════

@router.post("/logout", response_model=MessageResponse)
async def logout(
    payload: RefreshRequest,
    current_user: User  = Depends(get_current_user),
    db: AsyncSession    = Depends(get_db),
):
    """
    Revoke the provided refresh token (single-device logout).
    The access token remains valid until it expires naturally.
    """
    decoded = decode_refresh_token(payload.refresh_token)
    if decoded:
        jti = decoded.get("jti")
        rt_result = await db.execute(
            select(RefreshToken).where(
                and_(
                    RefreshToken.jti     == jti,
                    RefreshToken.user_id == current_user.id,
                )
            )
        )
        rt = rt_result.scalar_one_or_none()
        if rt:
            rt.revoke("logout")
            revoke_token_jti(jti)

    return MessageResponse(message="Logged out successfully.")


@router.post("/logout-all", response_model=MessageResponse)
async def logout_all_devices(
    current_user: User = Depends(get_current_user),
    db: AsyncSession   = Depends(get_db),
):
    """
    Revoke ALL active refresh tokens for the current user.
    Effectively logs out from every browser/device/app.
    """
    result = await db.execute(
        select(RefreshToken).where(
            and_(
                RefreshToken.user_id   == current_user.id,
                RefreshToken.is_revoked == False,
            )
        )
    )
    count = 0
    for rt in result.scalars().all():
        rt.revoke("logout_all")
        revoke_token_jti(rt.jti)
        count += 1

    return MessageResponse(message=f"Logged out from {count} active session(s).")


# ════════════════════════════════════════════════════════════════════════════
# PROFILE
# ════════════════════════════════════════════════════════════════════════════

@router.get("/me", response_model=UserProfile)
async def get_profile(current_user: User = Depends(get_current_user)):
    """Return the authenticated user's full profile."""
    return current_user


@router.patch("/me", response_model=UserProfile)
async def update_profile(
    payload:      UserProfileUpdate,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Partially update profile. Only provided (non-null) fields are changed."""
    updatable = [
        "full_name", "monthly_income", "currency",
        "savings_goal", "timezone", "avatar_url", "notification_prefs",
    ]
    for field in updatable:
        value = getattr(payload, field, None)
        if value is not None:
            setattr(current_user, field, value)
    current_user.touch()
    await db.flush()
    return current_user


# ════════════════════════════════════════════════════════════════════════════
# SESSIONS (active refresh tokens)
# ════════════════════════════════════════════════════════════════════════════

@router.get("/sessions", response_model=list[SessionOut])
async def list_sessions(
    current_user: User = Depends(get_current_user),
    db: AsyncSession   = Depends(get_db),
):
    """
    List all active login sessions (non-revoked refresh tokens).
    Useful for a 'logged-in devices' management UI.
    """
    result = await db.execute(
        select(RefreshToken).where(
            and_(
                RefreshToken.user_id    == current_user.id,
                RefreshToken.is_revoked == False,
                RefreshToken.expires_at  > datetime.now(timezone.utc),
            )
        ).order_by(RefreshToken.last_used_at.desc().nullsfirst())
    )
    sessions = result.scalars().all()
    return [
        SessionOut(
            id=s.id, device_label=s.device_label, ip_address=s.ip_address,
            created_at=s.created_at, last_used_at=s.last_used_at,
            expires_at=s.expires_at,
        )
        for s in sessions
    ]


@router.delete("/sessions/{session_id}", response_model=MessageResponse)
async def revoke_session(
    session_id:   int,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Revoke a specific session by ID (remote logout from one device)."""
    result = await db.execute(
        select(RefreshToken).where(
            and_(
                RefreshToken.id      == session_id,
                RefreshToken.user_id == current_user.id,
            )
        )
    )
    rt = result.scalar_one_or_none()
    if not rt:
        raise HTTPException(status_code=404, detail="Session not found.")
    rt.revoke("manual_revoke")
    revoke_token_jti(rt.jti)
    return MessageResponse(message="Session revoked.")


# ════════════════════════════════════════════════════════════════════════════
# PASSWORD MANAGEMENT
# ════════════════════════════════════════════════════════════════════════════

@router.post("/change-password", response_model=MessageResponse)
async def change_password(
    payload:      ChangePasswordRequest,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Change password — requires the current password for verification.
    Revokes all existing refresh tokens after password change.
    """
    if not verify_password(payload.current_password, current_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect.",
        )
    if payload.current_password == payload.new_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must differ from the current password.",
        )
    strength_errors = validate_password_strength(payload.new_password)
    if strength_errors:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "Password too weak.", "errors": strength_errors},
        )

    current_user.hashed_password = hash_password(payload.new_password)
    current_user.touch()

    # Revoke all refresh tokens — force re-login on all devices
    rt_result = await db.execute(
        select(RefreshToken).where(
            and_(RefreshToken.user_id == current_user.id, RefreshToken.is_revoked == False)
        )
    )
    for rt in rt_result.scalars().all():
        rt.revoke("password_change")
        revoke_token_jti(rt.jti)

    await db.flush()
    return MessageResponse(message="Password updated. Please log in again on all devices.")


@router.post(
    "/forgot-password",
    response_model=MessageResponse,
    dependencies=[Depends(_reset_limiter)],
)
async def forgot_password(
    payload: ForgotPasswordRequest,
    db:      AsyncSession = Depends(get_db),
):
    """
    "Request" a password reset token.
    Always returns 200 to prevent email enumeration attacks.
    In production, send the token to the user's email.
    """
    result = await db.execute(select(User).where(User.email == payload.email))
    user   = result.scalar_one_or_none()

    if user and user.is_active:
        reset_token = secrets.token_urlsafe(32)
        user.password_reset_token   = reset_token
        user.password_reset_expires = datetime.now(timezone.utc) + timedelta(hours=1)
        # In production: await email_service.send_reset(user.email, reset_token)

    # Always return same message regardless of whether user exists
    return MessageResponse(
        message="If that email is registered, you will receive a password reset link."
    )


@router.post("/reset-password", response_model=MessageResponse)
async def reset_password(
    payload: ResetPasswordRequest,
    db:      AsyncSession = Depends(get_db),
):
    """
    Reset password using the one-time token from the forgot-password email.
    Token expires after 1 hour.
    """
    result = await db.execute(
        select(User).where(User.password_reset_token == payload.token)
    )
    user = result.scalar_one_or_none()

    if not user or user.password_reset_expires is None:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token.")
    if datetime.now(timezone.utc) > user.password_reset_expires:
        raise HTTPException(status_code=400, detail="Password reset token has expired.")

    strength_errors = validate_password_strength(payload.new_password)
    if strength_errors:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "Password too weak.", "errors": strength_errors},
        )

    user.hashed_password        = hash_password(payload.new_password)
    user.password_reset_token   = None
    user.password_reset_expires = None
    user.touch()

    # Revoke all active sessions
    rt_result = await db.execute(
        select(RefreshToken).where(
            and_(RefreshToken.user_id == user.id, RefreshToken.is_revoked == False)
        )
    )
    for rt in rt_result.scalars().all():
        rt.revoke("password_reset")
        revoke_token_jti(rt.jti)

    return MessageResponse(message="Password reset successfully. Please log in.")


# ════════════════════════════════════════════════════════════════════════════
# EMAIL VERIFICATION
# ════════════════════════════════════════════════════════════════════════════

@router.post("/verify-email", response_model=MessageResponse)
async def verify_email(
    payload: VerifyEmailRequest,
    db:      AsyncSession = Depends(get_db),
):
    """
    Verify email address using the one-time token sent on registration.
    Marks the account as verified.
    """
    result = await db.execute(
        select(User).where(User.email_verify_token == payload.token)
    )
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(status_code=400, detail="Invalid verification token.")
    if user.is_verified:
        return MessageResponse(message="Email already verified.")

    user.is_verified       = True
    user.email_verify_token = None
    user.touch()

    return MessageResponse(message="Email verified successfully.")


# ════════════════════════════════════════════════════════════════════════════
# ACCOUNT DEACTIVATION
# ════════════════════════════════════════════════════════════════════════════

@router.post("/deactivate", response_model=MessageResponse)
async def deactivate_account(
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Soft-deactivate the account. Data is preserved; admin can reactivate."""
    current_user.is_active = False
    current_user.touch()

    # Revoke all refresh tokens
    rt_result = await db.execute(
        select(RefreshToken).where(
            and_(RefreshToken.user_id == current_user.id, RefreshToken.is_revoked == False)
        )
    )
    for rt in rt_result.scalars().all():
        rt.revoke("deactivation")
        revoke_token_jti(rt.jti)

    return MessageResponse(message="Account deactivated. Contact support to reactivate.")


# ════════════════════════════════════════════════════════════════════════════
# ADMIN ROUTES
# ════════════════════════════════════════════════════════════════════════════

@router.get("/admin/users", tags=["Admin"])
async def list_all_users(
    _admin: User       = Depends(get_admin_user),
    db:     AsyncSession = Depends(get_db),
):
    """[Admin only] List all registered users."""
    result = await db.execute(
        select(
            User.id, User.email, User.username, User.is_active,
            User.is_verified, User.created_at, User.last_login_at,
        ).order_by(User.created_at.desc())
    )
    rows = result.mappings().all()
    return list(rows)


@router.post("/admin/users/{user_id}/reactivate", tags=["Admin"], response_model=MessageResponse)
async def reactivate_user(
    user_id: int,
    _admin:  User         = Depends(get_admin_user),
    db:      AsyncSession = Depends(get_db),
):
    """[Admin only] Reactivate a deactivated user account."""
    result = await db.execute(select(User).where(User.id == user_id))
    user   = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    user.is_active = True
    user.touch()
    return MessageResponse(message=f"User {user.email} reactivated.")


@router.post("/admin/users/{user_id}/unlock", tags=["Admin"], response_model=MessageResponse)
async def unlock_user(
    user_id: int,
    _admin:  User         = Depends(get_admin_user),
    db:      AsyncSession = Depends(get_db),
):
    """[Admin only] Clear login lockout for a user."""
    result = await db.execute(select(User).where(User.id == user_id))
    user   = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    user.locked_until       = None
    user.failed_login_count = 0
    user.touch()
    return MessageResponse(message=f"Account lockout cleared for {user.email}.")
