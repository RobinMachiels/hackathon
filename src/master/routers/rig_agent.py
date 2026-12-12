"""Outbound-only rig agent polling, skin download, and status reporting routes."""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import FileResponse

from ..config import Settings
from ..db import now_iso
from ..deps import AuthenticatedRig, get_current_rig, get_db, get_settings
from ..schemas import JobStatusUpdateRequest, RigHeartbeatRequest

router = APIRouter(prefix="/rig-agent", tags=["rig-agent"])


@router.post("/heartbeat")
def rig_heartbeat(
    payload: RigHeartbeatRequest,
    rig: AuthenticatedRig = Depends(get_current_rig),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    now = now_iso()
    rig_status = "online" if payload.writable_ok else "error"
    error_msg = None if payload.writable_ok else (payload.error_message or "AC_CARS_DIR is not writable")

    conn.execute(
        """
        UPDATE rigs
        SET ac_cars_dir = COALESCE(?, ac_cars_dir),
            writable_ok = ?,
            last_seen_at = ?,
            status = ?,
            error_message = ?
        WHERE id = ?
        """,
        (
            payload.ac_cars_dir,
            1 if payload.writable_ok else 0,
            now,
            rig_status,
            error_msg,
            rig.id,
        ),
    )

    if payload.installed_skins is not None:
        reported_keys: set[tuple[str, str]] = set()
        for skin in payload.installed_skins:
            reported_keys.add((skin.car_id, skin.skin_folder_name))
            livery_row = conn.execute(
                "SELECT id FROM liveries WHERE car_id = ? AND skin_folder_name = ?",
                (skin.car_id, skin.skin_folder_name),
            ).fetchone()
            livery_id = livery_row["id"] if livery_row is not None else None
            conn.execute(
                """
                INSERT INTO rig_installed_skins (
                    rig_id, car_id, skin_folder_name, livery_id, zip_sha256, installed_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(rig_id, car_id, skin_folder_name) DO UPDATE SET
                    livery_id = COALESCE(excluded.livery_id, rig_installed_skins.livery_id),
                    zip_sha256 = COALESCE(excluded.zip_sha256, rig_installed_skins.zip_sha256)
                """,
                (rig.id, skin.car_id, skin.skin_folder_name, livery_id, skin.zip_sha256, now),
            )

        existing_rows = conn.execute(
            "SELECT car_id, skin_folder_name FROM rig_installed_skins WHERE rig_id = ?",
            (rig.id,),
        ).fetchall()
        for existing in existing_rows:
            key = (existing["car_id"], existing["skin_folder_name"])
            if key not in reported_keys:
                conn.execute(
                    """
                    DELETE FROM rig_installed_skins
                    WHERE rig_id = ? AND car_id = ? AND skin_folder_name = ?
                    """,
                    (rig.id, key[0], key[1]),
                )

    pending_jobs = int(
        conn.execute(
            "SELECT COUNT(*) AS cnt FROM deploy_jobs WHERE rig_id = ? AND status = 'queued'",
            (rig.id,),
        ).fetchone()["cnt"]
    )

    return {
        "server_time": now,
        "pending_jobs": pending_jobs,
    }


@router.get("/jobs/next")
def get_next_job(
    rig: AuthenticatedRig = Depends(get_current_rig),
    settings: Settings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_db),
) -> Any:
    while True:
        job = conn.execute(
            """
            SELECT id, action, car_id, skin_folder_name, livery_id
            FROM deploy_jobs
            WHERE rig_id = ? AND status = 'queued'
            ORDER BY created_at ASC, rowid ASC
            LIMIT 1
            """,
            (rig.id,),
        ).fetchone()

        if job is None:
            return Response(status_code=status.HTTP_204_NO_CONTENT)

        if job["action"] == "remove":
            return {
                "job": {
                    "id": job["id"],
                    "action": "remove",
                    "car_id": job["car_id"],
                    "skin_folder_name": job["skin_folder_name"],
                    "livery_id": job["livery_id"],
                    "zip_sha256": None,
                    "download_path": None,
                }
            }

        livery = (
            conn.execute(
                "SELECT id, zip_sha256 FROM liveries WHERE id = ?",
                (job["livery_id"],),
            ).fetchone()
            if job["livery_id"]
            else None
        )
        zip_path = (
            settings.liveries_dir / str(job["livery_id"]) / "skin.zip"
            if job["livery_id"]
            else None
        )
        if livery is None or zip_path is None or not zip_path.is_file():
            conn.execute(
                """
                UPDATE deploy_jobs
                SET status = 'failed',
                    error_message = 'Livery package no longer exists on Master Box',
                    updated_at = ?
                WHERE id = ?
                """,
                (now_iso(), job["id"]),
            )
            continue

        return {
            "job": {
                "id": job["id"],
                "action": "install",
                "car_id": job["car_id"],
                "skin_folder_name": job["skin_folder_name"],
                "livery_id": livery["id"],
                "zip_sha256": livery["zip_sha256"],
                "download_path": f"/api/v1/rig-agent/liveries/{livery['id']}/skin.zip",
            }
        }


@router.get("/liveries/{livery_id}/skin.zip")
def download_livery_zip(
    livery_id: str,
    _rig: AuthenticatedRig = Depends(get_current_rig),
    settings: Settings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_db),
) -> FileResponse:
    row = conn.execute(
        "SELECT id, skin_folder_name, zip_sha256 FROM liveries WHERE id = ?",
        (livery_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Livery not found")

    zip_path = settings.liveries_dir / livery_id / "skin.zip"
    if not zip_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Livery archive not found")

    return FileResponse(
        zip_path,
        media_type="application/zip",
        headers={
            "X-Content-SHA256": str(row["zip_sha256"]),
            "Content-Disposition": f'attachment; filename="{row["skin_folder_name"]}.zip"',
        },
    )


@router.post("/jobs/{job_id}/status")
def update_job_status(
    job_id: str,
    payload: JobStatusUpdateRequest,
    rig: AuthenticatedRig = Depends(get_current_rig),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, bool]:
    job = conn.execute(
        """
        SELECT id, rig_id, livery_id, action, car_id, skin_folder_name
        FROM deploy_jobs
        WHERE id = ? AND rig_id = ?
        """,
        (job_id, rig.id),
    ).fetchone()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deploy job not found")

    now = now_iso()
    conn.execute(
        """
        UPDATE deploy_jobs
        SET status = ?, error_message = ?, updated_at = ?
        WHERE id = ? AND rig_id = ?
        """,
        (payload.status, payload.error_message, now, job_id, rig.id),
    )

    if payload.status == "installed":
        zip_sha256 = None
        if job["livery_id"]:
            livery_row = conn.execute(
                "SELECT zip_sha256 FROM liveries WHERE id = ?",
                (job["livery_id"],),
            ).fetchone()
            if livery_row is not None:
                zip_sha256 = livery_row["zip_sha256"]

        conn.execute(
            """
            INSERT INTO rig_installed_skins (
                rig_id, car_id, skin_folder_name, livery_id, zip_sha256, installed_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(rig_id, car_id, skin_folder_name) DO UPDATE SET
                livery_id = excluded.livery_id,
                zip_sha256 = excluded.zip_sha256,
                installed_at = excluded.installed_at
            """,
            (
                rig.id,
                job["car_id"],
                job["skin_folder_name"],
                job["livery_id"],
                zip_sha256,
                now,
            ),
        )
    elif payload.status == "removed":
        conn.execute(
            """
            DELETE FROM rig_installed_skins
            WHERE rig_id = ? AND car_id = ? AND skin_folder_name = ?
            """,
            (rig.id, job["car_id"], job["skin_folder_name"]),
        )

    return {"ok": True}
