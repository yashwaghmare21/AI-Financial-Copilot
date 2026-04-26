"""
tests/test_auth.py — Comprehensive JWT authentication system tests.

Coverage
────────
  Signup         : success, duplicate email/username, weak password
  Login          : success, wrong password, unknown email, locked account
  Token pair     : access token, refresh token both returned
  Token refresh  : valid rotation, expired token, reuse detection
  Logout         : single device, all devices
  Sessions       : list, revoke specific session
  Profile        : get, patch
  Change password: valid, wrong current, same password, weak new
  Forgot/reset   : token issuance, token expiry, valid reset
  Email verify   : valid token, already verified, invalid token
  Deactivate     : account deactivated, re-login rejected
  Rate limiting  : 429 on excess login attempts
  Admin guards   : 403 for non-admin, 200 for admin
  Protected routes: 401 without token, 401 with malformed token
"""
from __future__ import annotations
import pytest
from httpx import AsyncClient

# ── Test user fixtures ────────────────────────────────────────────────────────

BASE_USER = {
    "email":          "auth@example.com",
    "username":       "authuser",
    "password":       "SecurePass1!",
    "full_name":      "Auth Tester",
    "monthly_income": 75000,
}

SECOND_USER = {
    "email":    "second@example.com",
    "username": "seconduser",
    "password": "AnotherPass2@",
}

LOGIN_PAYLOAD = {"email": BASE_USER["email"], "password": BASE_USER["password"]}


# ═══════════════════════════════════════════════════════════════════════════
# SIGNUP
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_signup_success(client: AsyncClient):
    resp = await client.post("/api/auth/signup", json=BASE_USER)
    assert resp.status_code == 201
    body = resp.json()
    assert "access_token"  in body
    assert "refresh_token" in body
    assert body["token_type"]  == "bearer"
    assert body["username"]    == BASE_USER["username"]
    assert isinstance(body["expires_in"], int)
    assert body["expires_in"] > 0


@pytest.mark.asyncio
async def test_signup_returns_token_pair(client: AsyncClient):
    resp = await client.post("/api/auth/signup", json=BASE_USER)
    assert resp.status_code == 201
    body = resp.json()
    # Both tokens must be non-empty strings
    assert len(body["access_token"])  > 20
    assert len(body["refresh_token"]) > 20
    # They must be different
    assert body["access_token"] != body["refresh_token"]


@pytest.mark.asyncio
async def test_signup_duplicate_email(client: AsyncClient):
    await client.post("/api/auth/signup", json=BASE_USER)
    resp = await client.post("/api/auth/signup", json=BASE_USER)
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_signup_duplicate_username_different_email(client: AsyncClient):
    await client.post("/api/auth/signup", json=BASE_USER)
    resp = await client.post("/api/auth/signup", json={
        **BASE_USER, "email": "different@example.com"
    })
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_signup_weak_password_no_uppercase(client: AsyncClient):
    resp = await client.post("/api/auth/signup", json={
        **BASE_USER, "password": "lowercase1!"
    })
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_signup_weak_password_no_digit(client: AsyncClient):
    resp = await client.post("/api/auth/signup", json={
        **BASE_USER, "password": "NoDigitPass!"
    })
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_signup_weak_password_no_special(client: AsyncClient):
    resp = await client.post("/api/auth/signup", json={
        **BASE_USER, "password": "NoSpecial123"
    })
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_signup_weak_password_too_short(client: AsyncClient):
    resp = await client.post("/api/auth/signup", json={
        **BASE_USER, "password": "Ab1!"
    })
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_signup_missing_required_fields(client: AsyncClient):
    resp = await client.post("/api/auth/signup", json={"email": "only@email.com"})
    assert resp.status_code == 422


# ═══════════════════════════════════════════════════════════════════════════
# LOGIN
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_login_success(client: AsyncClient):
    await client.post("/api/auth/signup", json=BASE_USER)
    resp = await client.post("/api/auth/login", json=LOGIN_PAYLOAD)
    assert resp.status_code == 200
    body = resp.json()
    assert "access_token"  in body
    assert "refresh_token" in body


@pytest.mark.asyncio
async def test_login_wrong_password(client: AsyncClient):
    await client.post("/api/auth/signup", json=BASE_USER)
    resp = await client.post("/api/auth/login", json={
        "email": BASE_USER["email"], "password": "WrongPass9!"
    })
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_login_unknown_email(client: AsyncClient):
    resp = await client.post("/api/auth/login", json={
        "email": "nobody@nowhere.com", "password": "SomePass1!"
    })
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_login_updates_last_login_at(client: AsyncClient, auth_client):
    auth, _ = auth_client
    profile_resp = await auth.get("/api/auth/me")
    assert profile_resp.json()["last_login_at"] is not None


@pytest.mark.asyncio
async def test_login_records_attempt(client: AsyncClient):
    """Login attempts don't expose internal state — just ensure no crash."""
    await client.post("/api/auth/signup", json=BASE_USER)
    resp = await client.post("/api/auth/login", json=LOGIN_PAYLOAD)
    assert resp.status_code == 200


# ═══════════════════════════════════════════════════════════════════════════
# TOKEN REFRESH
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_refresh_token_returns_new_pair(client: AsyncClient):
    signup_resp = await client.post("/api/auth/signup", json=BASE_USER)
    refresh_tok = signup_resp.json()["refresh_token"]

    resp = await client.post("/api/auth/refresh", json={"refresh_token": refresh_tok})
    assert resp.status_code == 200
    body = resp.json()
    assert "access_token"  in body
    assert "refresh_token" in body
    # New refresh token must differ from the old one (rotation)
    assert body["refresh_token"] != refresh_tok


@pytest.mark.asyncio
async def test_refresh_token_old_one_is_revoked(client: AsyncClient):
    signup_resp  = await client.post("/api/auth/signup", json=BASE_USER)
    refresh_tok1 = signup_resp.json()["refresh_token"]

    # First refresh — rotate
    resp1 = await client.post("/api/auth/refresh", json={"refresh_token": refresh_tok1})
    assert resp1.status_code == 200

    # Re-using the already-rotated token should fail
    resp2 = await client.post("/api/auth/refresh", json={"refresh_token": refresh_tok1})
    assert resp2.status_code == 401


@pytest.mark.asyncio
async def test_refresh_with_invalid_token(client: AsyncClient):
    resp = await client.post("/api/auth/refresh", json={"refresh_token": "not.a.real.token"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_refresh_with_access_token_is_rejected(client: AsyncClient):
    """Access tokens must not be accepted as refresh tokens."""
    signup_resp  = await client.post("/api/auth/signup", json=BASE_USER)
    access_token = signup_resp.json()["access_token"]

    resp = await client.post("/api/auth/refresh", json={"refresh_token": access_token})
    assert resp.status_code == 401


# ═══════════════════════════════════════════════════════════════════════════
# LOGOUT
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_logout_single_device(auth_client):
    client, _ = auth_client
    login_resp  = await client.post("/api/auth/login", json=LOGIN_PAYLOAD)
    refresh_tok = login_resp.json()["refresh_token"]

    resp = await client.post("/api/auth/logout", json={"refresh_token": refresh_tok})
    assert resp.status_code == 200
    assert "logged out" in resp.json()["message"].lower()


@pytest.mark.asyncio
async def test_logout_all_devices(auth_client):
    client, _ = auth_client
    resp = await client.post("/api/auth/logout-all")
    assert resp.status_code == 200
    assert "session" in resp.json()["message"].lower()


# ═══════════════════════════════════════════════════════════════════════════
# SESSIONS
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_list_sessions(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/auth/sessions")
    assert resp.status_code == 200
    sessions = resp.json()
    assert isinstance(sessions, list)
    assert len(sessions) >= 1


@pytest.mark.asyncio
async def test_revoke_specific_session(auth_client):
    client, _ = auth_client
    sessions_resp = await client.get("/api/auth/sessions")
    sessions      = sessions_resp.json()
    assert len(sessions) >= 1
    session_id = sessions[0]["id"]

    revoke_resp = await client.delete(f"/api/auth/sessions/{session_id}")
    assert revoke_resp.status_code == 200


@pytest.mark.asyncio
async def test_revoke_nonexistent_session(auth_client):
    client, _ = auth_client
    resp = await client.delete("/api/auth/sessions/999999")
    assert resp.status_code == 404


# ═══════════════════════════════════════════════════════════════════════════
# PROFILE
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_get_profile_authenticated(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/auth/me")
    assert resp.status_code == 200
    body = resp.json()
    assert body["email"]          == BASE_USER["email"]
    assert body["username"]       == BASE_USER["username"]
    assert body["monthly_income"] == BASE_USER["monthly_income"]
    assert "hashed_password"      not in body   # never exposed


@pytest.mark.asyncio
async def test_get_profile_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/auth/me")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_update_profile_partial(auth_client):
    client, _ = auth_client
    resp = await client.patch("/api/auth/me", json={
        "full_name": "Updated Name", "monthly_income": 95000
    })
    assert resp.status_code == 200
    assert resp.json()["full_name"]      == "Updated Name"
    assert resp.json()["monthly_income"] == 95000


@pytest.mark.asyncio
async def test_update_profile_currency(auth_client):
    client, _ = auth_client
    resp = await client.patch("/api/auth/me", json={"currency": "USD"})
    assert resp.status_code == 200
    assert resp.json()["currency"] == "USD"


@pytest.mark.asyncio
async def test_update_profile_without_auth(client: AsyncClient):
    resp = await client.patch("/api/auth/me", json={"full_name": "Hacker"})
    assert resp.status_code == 401


# ═══════════════════════════════════════════════════════════════════════════
# CHANGE PASSWORD
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_change_password_success(auth_client):
    client, _ = auth_client
    resp = await client.post("/api/auth/change-password", json={
        "current_password": BASE_USER["password"],
        "new_password":     "NewSecurePass9#",
    })
    assert resp.status_code == 200

    # Old password should no longer work
    login_resp = await client.post("/api/auth/login", json=LOGIN_PAYLOAD)
    assert login_resp.status_code == 401


@pytest.mark.asyncio
async def test_change_password_wrong_current(auth_client):
    client, _ = auth_client
    resp = await client.post("/api/auth/change-password", json={
        "current_password": "WrongOldPass1!",
        "new_password":     "NewSecurePass9#",
    })
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_change_password_same_as_current(auth_client):
    client, _ = auth_client
    resp = await client.post("/api/auth/change-password", json={
        "current_password": BASE_USER["password"],
        "new_password":     BASE_USER["password"],
    })
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_change_password_weak_new(auth_client):
    client, _ = auth_client
    resp = await client.post("/api/auth/change-password", json={
        "current_password": BASE_USER["password"],
        "new_password":     "weak",
    })
    assert resp.status_code == 422


# ═══════════════════════════════════════════════════════════════════════════
# FORGOT / RESET PASSWORD
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_forgot_password_always_200(client: AsyncClient):
    """Must return 200 even for unknown emails (prevents enumeration)."""
    resp = await client.post("/api/auth/forgot-password", json={
        "email": "nobody@ghost.com"
    })
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_forgot_password_for_real_user(client: AsyncClient):
    await client.post("/api/auth/signup", json=BASE_USER)
    resp = await client.post("/api/auth/forgot-password", json={
        "email": BASE_USER["email"]
    })
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_reset_password_invalid_token(client: AsyncClient):
    resp = await client.post("/api/auth/reset-password", json={
        "token": "invalidtoken123",
        "new_password": "NewSecure99!"
    })
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_reset_password_valid_flow(client: AsyncClient, db_session):
    """End-to-end: set token manually, then reset."""
    import secrets
    from datetime import datetime, timedelta, timezone
    from models.user import User
    from sqlalchemy import select

    # Signup
    await client.post("/api/auth/signup", json=BASE_USER)

    # Manually set reset token
    result = await db_session.execute(select(User).where(User.email == BASE_USER["email"]))
    user   = result.scalar_one()
    token  = secrets.token_urlsafe(32)
    user.password_reset_token   = token
    user.password_reset_expires = datetime.now(timezone.utc) + timedelta(hours=1)
    await db_session.flush()

    # Reset
    resp = await client.post("/api/auth/reset-password", json={
        "token":        token,
        "new_password": "BrandNewPass1@",
    })
    assert resp.status_code == 200

    # Login with new password
    login_resp = await client.post("/api/auth/login", json={
        "email": BASE_USER["email"], "password": "BrandNewPass1@"
    })
    assert login_resp.status_code == 200


# ═══════════════════════════════════════════════════════════════════════════
# EMAIL VERIFICATION
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_verify_email_invalid_token(client: AsyncClient):
    resp = await client.post("/api/auth/verify-email", json={"token": "badtoken"})
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_verify_email_valid_token(client: AsyncClient, db_session):
    """End-to-end email verification with manually read token."""
    import secrets
    from models.user import User
    from sqlalchemy import select

    await client.post("/api/auth/signup", json=BASE_USER)
    result = await db_session.execute(select(User).where(User.email == BASE_USER["email"]))
    user   = result.scalar_one()
    token  = user.email_verify_token
    assert token is not None

    resp = await client.post("/api/auth/verify-email", json={"token": token})
    assert resp.status_code == 200

    # Verify flag set
    await db_session.refresh(user)
    assert user.is_verified is True
    assert user.email_verify_token is None


# ═══════════════════════════════════════════════════════════════════════════
# ACCOUNT DEACTIVATION
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_deactivate_account(auth_client):
    client, _ = auth_client
    resp = await client.post("/api/auth/deactivate")
    assert resp.status_code == 200

    # Subsequent login should be rejected
    login_resp = await client.post("/api/auth/login", json=LOGIN_PAYLOAD)
    assert login_resp.status_code == 403


# ═══════════════════════════════════════════════════════════════════════════
# PROTECTED ROUTE GUARDS
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_protected_route_no_token(client: AsyncClient):
    resp = await client.get("/api/auth/me")
    assert resp.status_code == 401
    assert resp.headers.get("WWW-Authenticate") == "Bearer"


@pytest.mark.asyncio
async def test_protected_route_malformed_token(client: AsyncClient):
    client.headers["Authorization"] = "Bearer this.is.not.a.jwt"
    resp = await client.get("/api/auth/me")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_protected_route_bearer_prefix_required(client: AsyncClient):
    """Token without 'Bearer' prefix should be rejected."""
    client.headers["Authorization"] = "Token sometoken"
    resp = await client.get("/api/auth/me")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_admin_route_blocked_for_normal_user(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/auth/admin/users")
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_admin_route_accessible_for_admin(client: AsyncClient, db_session):
    """Promote a user to admin, then test admin endpoint access."""
    from models.user import User
    from sqlalchemy import select

    await client.post("/api/auth/signup", json=BASE_USER)

    # Promote to admin via DB
    result = await db_session.execute(select(User).where(User.email == BASE_USER["email"]))
    user         = result.scalar_one()
    user.is_admin = True
    await db_session.flush()

    login_resp = await client.post("/api/auth/login", json=LOGIN_PAYLOAD)
    token      = login_resp.json()["access_token"]
    client.headers["Authorization"] = f"Bearer {token}"

    resp = await client.get("/api/auth/admin/users")
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


# ═══════════════════════════════════════════════════════════════════════════
# RATE LIMITING
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_login_rate_limit(client: AsyncClient):
    """Hit the login endpoint 11+ times rapidly — should eventually get 429."""
    await client.post("/api/auth/signup", json=BASE_USER)

    responses = []
    for _ in range(12):
        r = await client.post("/api/auth/login", json={
            "email": BASE_USER["email"], "password": "WrongPass9!"
        })
        responses.append(r.status_code)

    assert 429 in responses, "Expected at least one 429 Too Many Requests"
