"""Authentication routes: login, refresh, logout, and current user."""

from __future__ import annotations

import sqlite3
from datetime import timedelta

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status

from ..config import Settings
from ..db import now_iso, now_utc, parse_iso
from ..deps import AuthenticatedUser, get_current_user, get_db, get_settings, is_cookie_secure
from ..schemas import LoginRequest, LoginResponse, RefreshResponse, UserOut
from ..security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    needs_rehash,
    sha256_hex,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE_NAME = "refresh_token"
REFRESH_COOKIE_PATH = "/api/v1/auth"


def _set_refresh_cookie(response: Response, token: str, *, secure: bool, max_age_days: int) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=secure,
        samesite="strict",
        max_age=max_age_days * 86400,
        path=REFRESH_COOKIE_PATH,
    )


def _clear_refresh_cookie(response: Response, *, secure: bool) -> None:
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=secure,
        samesite="strict",
    )


@router.post("/login", response_model=LoginResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_db),
) -> LoginResponse:
    row = conn.execute(
        "SELECT id, username, password_hash, role, is_active FROM users WHERE username = ?",
        (payload.username.strip(),),
    ).fetchone()

    if row is None or not row["is_active"] or not verify_password(row["password_hash"], payload.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )

    if needs_rehash(row["password_hash"]):
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (hash_password(payload.password), row["id"]),
        )

    raw_refresh = generate_refresh_token()
    refresh_hash = sha256_hex(raw_refresh)
    expires_at = (now_utc() + timedelta(days=settings.refresh_token_expire_days)).isoformat()
    conn.execute(
        "INSERT INTO refresh_tokens (token_hash, user_id, expires_at, revoked_at) VALUES (?, ?, ?, NULL)",
        (refresh_hash, row["id"], expires_at),
    )

    access_token = create_access_token(
        user_id=row["id"],
        username=row["username"],
        role=row["role"],
        secret=settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
        expires_seconds=settings.access_token_expire_seconds,
    )

    _set_refresh_cookie(
        response,
        raw_refresh,
        secure=is_cookie_secure(request, settings),
        max_age_days=settings.refresh_token_expire_days,
    )

    return LoginResponse(
        access_token=access_token,
        expires_in=settings.access_token_expire_seconds,
        user=UserOut(id=row["id"], username=row["username"], role=row["role"]),
    )


@router.post("/refresh", response_model=RefreshResponse)
def refresh_session(
    request: Request,
    response: Response,
    refresh_token: str | None = Cookie(default=None, alias=REFRESH_COOKIE_NAME),
    settings: Settings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_db),
) -> RefreshResponse:
    if not refresh_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing refresh token cookie",
        )

    token_hash = sha256_hex(refresh_token)
    row = conn.execute(
        """
        SELECT rt.token_hash, rt.user_id, rt.expires_at, rt.revoked_at,
               u.username, u.role, u.is_active
        FROM refresh_tokens rt
        JOIN users u ON u.id = rt.user_id
        WHERE rt.token_hash = ?
        """,
        (token_hash,),
    ).fetchone()

    now = now_utc()
    if (
        row is None
        or row["revoked_at"] is not None
        or parse_iso(row["expires_at"]) <= now
        or not row["is_active"]
    ):
        _clear_refresh_cookie(response, secure=is_cookie_secure(request, settings))
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
        )

    # Rotate refresh token atomically within the request transaction.
    cur = conn.execute(
        "UPDATE refresh_tokens SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
        (now.isoformat(), token_hash),
    )
    if cur.rowcount != 1:
        _clear_refresh_cookie(response, secure=is_cookie_secure(request, settings))
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token already used",
        )

    new_refresh = generate_refresh_token()
    new_hash = sha256_hex(new_refresh)
    new_expires = (now + timedelta(days=settings.refresh_token_expire_days)).isoformat()
    conn.execute(
        "INSERT INTO refresh_tokens (token_hash, user_id, expires_at, revoked_at) VALUES (?, ?, ?, NULL)",
        (new_hash, row["user_id"], new_expires),
    )

    access_token = create_access_token(
        user_id=row["user_id"],
        username=row["username"],
        role=row["role"],
        secret=settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
        expires_seconds=settings.access_token_expire_seconds,
    )

    _set_refresh_cookie(
        response,
        new_refresh,
        secure=is_cookie_secure(request, settings),
        max_age_days=settings.refresh_token_expire_days,
    )

    return RefreshResponse(
        access_token=access_token,
        expires_in=settings.access_token_expire_seconds,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    refresh_token: str | None = Cookie(default=None, alias=REFRESH_COOKIE_NAME),
    settings: Settings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_db),
) -> Response:
    if refresh_token:
        conn.execute(
            "UPDATE refresh_tokens SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
            (now_iso(), sha256_hex(refresh_token)),
        )
    _clear_refresh_cookie(response, secure=is_cookie_secure(request, settings))
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me", response_model=UserOut)
def get_me(user: AuthenticatedUser = Depends(get_current_user)) -> UserOut:
    return UserOut(id=user.id, username=user.username, role=user.role)
