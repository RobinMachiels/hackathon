"""Rig management routes (listing, provisioning, token rotation)."""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from ..db import now_iso, now_utc, parse_iso
from ..deps import AuthenticatedUser, get_current_user, get_db, require_admin
from ..schemas import CreateRigRequest
from ..security import generate_rig_token, sha256_hex

router = APIRouter(prefix="/rigs", tags=["rigs"])

ONLINE_HEARTBEAT_TTL_SECONDS = 30.0


def _effective_status(row: sqlite3.Row) -> str:
    last_seen = row["last_seen_at"]
    if not last_seen:
        return "offline"
    age = (now_utc() - parse_iso(last_seen)).total_seconds()
    if age > ONLINE_HEARTBEAT_TTL_SECONDS:
        return "offline"
    return str(row["status"])


@router.get("")
def list_rigs(
    _user: AuthenticatedUser = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT r.id, r.name, r.ac_cars_dir, r.writable_ok, r.last_seen_at,
               r.status, r.error_message, r.created_at,
               COUNT(ris.skin_folder_name) AS installed_count
        FROM rigs r
        LEFT JOIN rig_installed_skins ris ON ris.rig_id = r.id
        GROUP BY r.id
        ORDER BY r.id ASC
        """
    ).fetchall()

    return [
        {
            "id": row["id"],
            "name": row["name"],
            "status": _effective_status(row),
            "writable_ok": bool(row["writable_ok"]),
            "last_seen_at": row["last_seen_at"],
            "installed_count": int(row["installed_count"]),
            "ac_cars_dir": row["ac_cars_dir"],
            "error_message": row["error_message"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_rig(
    payload: CreateRigRequest,
    _admin: AuthenticatedUser = Depends(require_admin),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    raw_token = generate_rig_token()
    token_hash = sha256_hex(raw_token)
    created_at = now_iso()

    try:
        conn.execute(
            """
            INSERT INTO rigs (id, name, token_hash, writable_ok, status, created_at)
            VALUES (?, ?, ?, 0, 'offline', ?)
            """,
            (payload.id, payload.name, token_hash, created_at),
        )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Rig ID or name already exists",
        ) from exc

    return {
        "id": payload.id,
        "name": payload.name,
        "rig_token": raw_token,
    }


@router.post("/{rig_id}/rotate-token")
def rotate_rig_token(
    rig_id: str,
    _admin: AuthenticatedUser = Depends(require_admin),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    raw_token = generate_rig_token()
    token_hash = sha256_hex(raw_token)
    cur = conn.execute(
        "UPDATE rigs SET token_hash = ? WHERE id = ?",
        (token_hash, rig_id),
    )
    if cur.rowcount == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rig not found")
    return {"rig_token": raw_token}
