"""Livery studio and library routes."""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import uuid
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import FileResponse
from pydantic import ValidationError

from src.schema import LiverySpec

from ..config import Settings
from ..db import now_iso
from ..deps import AuthenticatedUser, get_current_user, get_db, get_settings, require_admin
from ..schemas import CreateLiveryRequest, LookupBrandRequest, validate_safe_identifier
from ..services import compile_and_package_livery, lookup_brand_defaults

router = APIRouter(prefix="/liveries", tags=["liveries"])

LOGO_FILENAME_RE = re.compile(r"^[a-z0-9_]+\.png$")


def _row_to_livery(row: sqlite3.Row) -> dict[str, Any]:
    livery_id = row["id"]
    return {
        "id": livery_id,
        "car_id": row["car_id"],
        "skin_folder_name": row["skin_folder_name"],
        "skin_name": row["skin_name"],
        "brand_name": row["brand_name"],
        "zip_sha256": row["zip_sha256"],
        "zip_size_bytes": row["zip_size_bytes"],
        "preview_url": f"/api/v1/liveries/{livery_id}/preview.jpg",
        "spec": json.loads(row["spec_json"]),
        "created_by": row["created_by"],
        "created_at": row["created_at"],
    }


@router.post("/lookup-brand")
def lookup_brand_route(
    payload: LookupBrandRequest,
    _user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    try:
        return lookup_brand_defaults(
            payload.company_name,
            car_id=payload.car_id,
            settings=settings,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/brand-logos/{filename}")
def get_brand_logo(
    filename: str,
    _user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    if not LOGO_FILENAME_RE.fullmatch(filename):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Brand logo not found")
    logo_path = (settings.brand_logos_dir / filename).resolve()
    if not logo_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Brand logo not found")
    return FileResponse(logo_path, media_type="image/png")


@router.post("", status_code=status.HTTP_201_CREATED)
def create_livery(
    payload: CreateLiveryRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    try:
        preview_spec = LiverySpec(**payload.spec)
        validate_safe_identifier(preview_spec.car_id, "car_id")
        validate_safe_identifier(preview_spec.skin_folder_name, "skin_folder_name")
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    existing = conn.execute(
        "SELECT id FROM liveries WHERE car_id = ? AND skin_folder_name = ?",
        (preview_spec.car_id, preview_spec.skin_folder_name),
    ).fetchone()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Livery '{preview_spec.car_id}/{preview_spec.skin_folder_name}' already exists",
        )

    livery_id = str(uuid.uuid4())
    created_at = now_iso()

    try:
        spec, zip_sha256, zip_size_bytes, livery_dir = compile_and_package_livery(
            livery_id=livery_id,
            mode=payload.mode,
            raw_spec=payload.spec,
            art_prompt=payload.art_prompt,
            art_kind=payload.art_kind,
            settings=settings,
        )
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    try:
        conn.execute(
            """
            INSERT INTO liveries (
                id, car_id, skin_folder_name, skin_name, brand_name,
                spec_json, zip_sha256, zip_size_bytes, created_by, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                livery_id,
                spec.car_id,
                spec.skin_folder_name,
                spec.skin_name,
                spec.brand_name,
                json.dumps(spec.model_dump()),
                zip_sha256,
                zip_size_bytes,
                user.id,
                created_at,
            ),
        )
    except sqlite3.IntegrityError as exc:
        shutil.rmtree(livery_dir, ignore_errors=True)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Livery '{spec.car_id}/{spec.skin_folder_name}' already exists",
        ) from exc

    return {
        "id": livery_id,
        "car_id": spec.car_id,
        "skin_folder_name": spec.skin_folder_name,
        "skin_name": spec.skin_name,
        "brand_name": spec.brand_name,
        "zip_sha256": zip_sha256,
        "zip_size_bytes": zip_size_bytes,
        "preview_url": f"/api/v1/liveries/{livery_id}/preview.jpg",
        "spec": spec.model_dump(),
        "created_by": user.id,
        "created_at": created_at,
    }


@router.get("")
def list_liveries(
    car_id: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _user: AuthenticatedUser = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    clauses: list[str] = []
    params: list[Any] = []

    if car_id and car_id.strip():
        clauses.append("car_id = ?")
        params.append(car_id.strip())
    if q and q.strip():
        term = f"%{q.strip().lower()}%"
        clauses.append(
            "(LOWER(skin_name) LIKE ? OR LOWER(brand_name) LIKE ? OR LOWER(skin_folder_name) LIKE ? OR LOWER(car_id) LIKE ?)"
        )
        params.extend([term, term, term, term])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    total = int(
        conn.execute(f"SELECT COUNT(*) AS cnt FROM liveries {where_sql}", params).fetchone()["cnt"]
    )
    rows = conn.execute(
        f"""
        SELECT id, car_id, skin_folder_name, skin_name, brand_name,
               spec_json, zip_sha256, zip_size_bytes, created_by, created_at
        FROM liveries
        {where_sql}
        ORDER BY created_at DESC
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()

    return {
        "items": [_row_to_livery(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/{livery_id}/preview.jpg")
def get_livery_preview(
    livery_id: str,
    _user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_db),
) -> FileResponse:
    row = conn.execute("SELECT id FROM liveries WHERE id = ?", (livery_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Livery not found")
    preview_path = settings.liveries_dir / livery_id / "preview.jpg"
    if not preview_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Preview image not found")
    return FileResponse(preview_path, media_type="image/jpeg")


@router.delete("/{livery_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_livery(
    livery_id: str,
    _admin: AuthenticatedUser = Depends(require_admin),
    settings: Settings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_db),
) -> Response:
    cur = conn.execute("DELETE FROM liveries WHERE id = ?", (livery_id,))
    if cur.rowcount == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Livery not found")
    shutil.rmtree(settings.liveries_dir / livery_id, ignore_errors=True)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
