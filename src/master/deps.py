"""FastAPI dependency injection helpers for settings, DB, and authentication."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Optional

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import Settings
from .db import connect
from .security import decode_access_token, sha256_hex

_bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedUser:
    id: str
    username: str
    role: str


@dataclass(frozen=True)
class AuthenticatedRig:
    id: str
    name: str


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_db(settings: Settings = Depends(get_settings)):
    conn = connect(settings.db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def is_cookie_secure(request: Request, settings: Settings) -> bool:
    mode = settings.cookie_secure_mode.lower()
    if mode in ("true", "1", "yes"):
        return True
    if mode in ("false", "0", "no"):
        return False
    forwarded_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    return request.url.scheme == "https" or forwarded_proto == "https"


def _extract_bearer(credentials: Optional[HTTPAuthorizationCredentials]) -> str:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return credentials.credentials


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
    settings: Settings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_db),
) -> AuthenticatedUser:
    token = _extract_bearer(credentials)
    try:
        payload = decode_access_token(
            token,
            secret=settings.jwt_secret,
            algorithm=settings.jwt_algorithm,
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    row = conn.execute(
        "SELECT id, username, role, is_active FROM users WHERE id = ?",
        (payload["sub"],),
    ).fetchone()
    if row is None or not row["is_active"]:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return AuthenticatedUser(id=row["id"], username=row["username"], role=row["role"])


def require_admin(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required",
        )
    return user


def get_current_rig(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
    conn: sqlite3.Connection = Depends(get_db),
) -> AuthenticatedRig:
    token = _extract_bearer(credentials)
    token_hash = sha256_hex(token)
    row = conn.execute(
        "SELECT id, name FROM rigs WHERE token_hash = ?",
        (token_hash,),
    ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid rig bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return AuthenticatedRig(id=row["id"], name=row["name"])
