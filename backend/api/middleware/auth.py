"""
api/middleware/auth.py — FastAPI auth dependencies.

Exports
───────
  get_current_user        — Requires valid access token → User ORM object
  get_current_active_user — Same + raises 403 if account is deactivated
  get_admin_user          — Same + raises 403 if user is not is_admin
  get_optional_user       — Returns User or None (for public endpoints)
  RateLimiter             — In-process rate limiter for auth endpoints
"""
import time
from collections import defaultdict
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from core.security import decode_access_token
from db.session import get_db
from models.user import User

# OAuth2 scheme — tokenUrl is shown in Swagger "Authorize" dialog
oauth2_scheme          = OAuth2PasswordBearer(tokenUrl="/api/auth/login")
oauth2_scheme_optional = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


# ── Core user loader ──────────────────────────────────────────────────────────

async def _load_user_from_token(
    token: str,
    db: AsyncSession,
    raise_on_inactive: bool = True,
) -> Optional[User]:
    """
    Shared logic: decode token → look up user in DB.
    Returns None if token is invalid; raises HTTPException if user is inactive
    and raise_on_inactive is True.
    """
    payload = decode_access_token(token)
    if payload is None:
        return None

    user_id = payload.get("sub")
    if user_id is None:
        return None

    result = await db.execute(select(User).where(User.id == int(user_id)))
    user   = result.scalar_one_or_none()

    if user is None:
        return None
    if raise_on_inactive and not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has been deactivated.",
        )
    return user


# ── Public dependency: requires valid token ───────────────────────────────────

async def get_current_user(
    token: str            = Depends(oauth2_scheme),
    db:    AsyncSession   = Depends(get_db),
) -> User:
    """
    FastAPI dependency — validates the Bearer token and returns the User.

    Usage:
        @router.get("/protected")
        async def endpoint(user: User = Depends(get_current_user)):
            ...

    Raises HTTP 401 if the token is missing, malformed, or expired.
    Raises HTTP 403 if the account is deactivated.
    """
    user = await _load_user_from_token(token, db)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


# ── Active user guard (alias with clearer name) ───────────────────────────────

async def get_current_active_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """
    Same as get_current_user — explicitly documents intent that the route
    requires an active (non-deactivated) account.
    """
    if not current_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has been deactivated.",
        )
    return current_user


# ── Admin guard ───────────────────────────────────────────────────────────────

async def get_admin_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """
    Dependency for admin-only routes.
    Raises HTTP 403 if the authenticated user is not an admin.

    Usage:
        @router.delete("/admin/users/{user_id}")
        async def delete_user(admin: User = Depends(get_admin_user)):
            ...
    """
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator privileges required.",
        )
    return current_user


# ── Optional auth (public + authenticated access) ─────────────────────────────

async def get_optional_user(
    token: Optional[str] = Depends(oauth2_scheme_optional),
    db:    AsyncSession  = Depends(get_db),
) -> Optional[User]:
    """
    Returns the authenticated User if a valid token is provided, else None.
    Use for routes that work for both anonymous and authenticated users.

    Usage:
        @router.get("/public")
        async def endpoint(user: Optional[User] = Depends(get_optional_user)):
            if user:
                # personalized response
            else:
                # generic response
    """
    if not token:
        return None
    return await _load_user_from_token(token, db, raise_on_inactive=False)


# ── In-process rate limiter ───────────────────────────────────────────────────

class _RateLimitStore:
    """
    Sliding-window in-process rate limit store.
    Thread-safe for single-worker deployments.
    Use Redis for multi-worker / multi-instance setups.
    """
    def __init__(self):
        # { key: [timestamp, timestamp, ...] }
        self._windows: dict[str, list[float]] = defaultdict(list)

    def check(self, key: str, max_calls: int, window_seconds: int) -> tuple[bool, int]:
        """
        Returns (allowed: bool, retry_after_seconds: int).
        Prunes old entries before checking.
        """
        now    = time.monotonic()
        cutoff = now - window_seconds
        calls  = self._windows[key]

        # Prune expired entries
        self._windows[key] = [t for t in calls if t > cutoff]

        if len(self._windows[key]) >= max_calls:
            oldest     = self._windows[key][0]
            retry_after = int(window_seconds - (now - oldest)) + 1
            return False, retry_after

        self._windows[key].append(now)
        return True, 0


_store = _RateLimitStore()


class RateLimiter:
    """
    FastAPI dependency factory for rate limiting.

    Usage:
        @router.post("/login")
        async def login(
            request: Request,
            _: None = Depends(RateLimiter(max_calls=5, window_seconds=60)),
        ):

    Limits by client IP address. Falls back to "unknown" if IP is not determinable.
    """
    def __init__(self, max_calls: int = 10, window_seconds: int = 60):
        self.max_calls      = max_calls
        self.window_seconds = window_seconds

    async def __call__(self, request: Request) -> None:
        ip  = request.client.host if request.client else "unknown"
        key = f"rate:{request.url.path}:{ip}"

        allowed, retry_after = _store.check(key, self.max_calls, self.window_seconds)
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many requests. Please wait {retry_after} seconds.",
                headers={"Retry-After": str(retry_after)},
            )
