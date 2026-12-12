"""Deployment queueing and status routes."""

from __future__ import annotations

import sqlite3
import uuid
from typing import Any, Optional, Union

from fastapi import APIRouter, Depends, HTTPException, Query, status

from ..db import now_iso
from ..deps import AuthenticatedUser, get_current_user, get_db
from ..schemas import CreateDeploymentRequest, RemoveDeploymentRequest

router = APIRouter(prefix="/deployments", tags=["deployments"])


def _resolve_target_rigs(
    target: Union[str, list[str]],
    conn: sqlite3.Connection,
) -> list[str]:
    if target == "all":
        rows = conn.execute("SELECT id FROM rigs ORDER BY id ASC").fetchall()
        return [str(r["id"]) for r in rows]

    if not target:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="target rig list must not be empty",
        )

    deduped = list(dict.fromkeys(r.strip() for r in target if r.strip()))
    if not deduped:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="target rig list must not be empty",
        )

    placeholders = ",".join("?" for _ in deduped)
    found_rows = conn.execute(
        f"SELECT id FROM rigs WHERE id IN ({placeholders})",
        deduped,
    ).fetchall()
    found_ids = {str(r["id"]) for r in found_rows}
    missing = [rig_id for rig_id in deduped if rig_id not in found_ids]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown rig_id(s): {', '.join(missing)}",
        )
    return deduped


def _row_to_job(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "rig_id": row["rig_id"],
        "livery_id": row["livery_id"],
        "action": row["action"],
        "car_id": row["car_id"],
        "skin_folder_name": row["skin_folder_name"],
        "status": row["status"],
        "error_message": row["error_message"],
        "requested_by": row["requested_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def deploy_livery(
    payload: CreateDeploymentRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, list[dict[str, Any]]]:
    livery = conn.execute(
        "SELECT id, car_id, skin_folder_name FROM liveries WHERE id = ?",
        (payload.livery_id,),
    ).fetchone()
    if livery is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Livery not found")

    rig_ids = _resolve_target_rigs(payload.target, conn)
    now = now_iso()
    jobs: list[dict[str, Any]] = []

    for rig_id in rig_ids:
        job_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO deploy_jobs (
                id, rig_id, livery_id, action, car_id, skin_folder_name,
                status, error_message, requested_by, created_at, updated_at
            )
            VALUES (?, ?, ?, 'install', ?, ?, 'queued', NULL, ?, ?, ?)
            """,
            (
                job_id,
                rig_id,
                livery["id"],
                livery["car_id"],
                livery["skin_folder_name"],
                user.id,
                now,
                now,
            ),
        )
        jobs.append(
            {
                "id": job_id,
                "rig_id": rig_id,
                "livery_id": livery["id"],
                "action": "install",
                "car_id": livery["car_id"],
                "skin_folder_name": livery["skin_folder_name"],
                "status": "queued",
                "error_message": None,
                "requested_by": user.id,
                "created_at": now,
                "updated_at": now,
            }
        )

    return {"jobs": jobs}


@router.post("/remove", status_code=status.HTTP_202_ACCEPTED)
def remove_skin_deployment(
    payload: RemoveDeploymentRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, list[dict[str, Any]]]:
    rig_ids = _resolve_target_rigs(payload.target, conn)
    livery = conn.execute(
        "SELECT id FROM liveries WHERE car_id = ? AND skin_folder_name = ?",
        (payload.car_id, payload.skin_folder_name),
    ).fetchone()
    livery_id = livery["id"] if livery is not None else None

    now = now_iso()
    jobs: list[dict[str, Any]] = []

    for rig_id in rig_ids:
        job_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO deploy_jobs (
                id, rig_id, livery_id, action, car_id, skin_folder_name,
                status, error_message, requested_by, created_at, updated_at
            )
            VALUES (?, ?, ?, 'remove', ?, ?, 'queued', NULL, ?, ?, ?)
            """,
            (
                job_id,
                rig_id,
                livery_id,
                payload.car_id,
                payload.skin_folder_name,
                user.id,
                now,
                now,
            ),
        )
        jobs.append(
            {
                "id": job_id,
                "rig_id": rig_id,
                "livery_id": livery_id,
                "action": "remove",
                "car_id": payload.car_id,
                "skin_folder_name": payload.skin_folder_name,
                "status": "queued",
                "error_message": None,
                "requested_by": user.id,
                "created_at": now,
                "updated_at": now,
            }
        )

    return {"jobs": jobs}


@router.get("")
def list_deployments(
    rig_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    _user: AuthenticatedUser = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    if rig_id and rig_id.strip():
        rows = conn.execute(
            """
            SELECT id, rig_id, livery_id, action, car_id, skin_folder_name,
                   status, error_message, requested_by, created_at, updated_at
            FROM deploy_jobs
            WHERE rig_id = ?
            ORDER BY created_at DESC, rowid DESC
            LIMIT ?
            """,
            (rig_id.strip(), limit),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT id, rig_id, livery_id, action, car_id, skin_folder_name,
                   status, error_message, requested_by, created_at, updated_at
            FROM deploy_jobs
            ORDER BY created_at DESC, rowid DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    return [_row_to_job(row) for row in rows]
