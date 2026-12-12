"""Unit and integration tests for the Master Box FastAPI backend."""

from __future__ import annotations

import hashlib
import io
import sqlite3
import subprocess
import sys
import uuid
import zipfile
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

HACKATHON_ROOT = Path(__file__).resolve().parents[1]
if str(HACKATHON_ROOT) not in sys.path:
    sys.path.insert(0, str(HACKATHON_ROOT))

from src.master.config import Settings
from src.master.db import get_conn, now_utc
from src.master.security import hash_password
from src.master.seed import seed_database


@pytest.fixture()
def offline_brand_and_art(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests deterministic and fast without making outbound HTTP calls."""
    monkeypatch.setenv("MASTER_DISABLE_AUTO_BRAND_FETCH", "1")
    monkeypatch.setattr(
        "src.brand.resolver.fetch_logo_candidates",
        lambda *args, **kwargs: (iter(()), {"domain": "spotify.com", "label": "Spotify"}),
    )
    monkeypatch.setattr(
        "src.brand.pollinations.fetch_pollinations_image",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("offline test mode")),
    )


@pytest.fixture()
def master_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, offline_brand_and_art: None):
    data_dir = tmp_path / "master_data"
    monkeypatch.setenv("MASTER_DATA_DIR", str(data_dir))
    from src.master.app import create_app

    settings = Settings.from_env(
        data_dir=data_dir,
        jwt_secret="test-jwt-secret-key-at-least-32-bytes-long",
        cookie_secure_mode="auto",
    )
    seeded = seed_database(
        settings,
        username="admin",
        password="AdminPassword123!",
        rig_id="rig-01",
        rig_name="Sim Rig #1",
    )
    # Also create an operator user to test RBAC permissions.
    with get_conn(settings.db_path) as conn:
        conn.execute(
            """
            INSERT INTO users (id, username, password_hash, role, is_active, created_at)
            VALUES (?, 'operator', ?, 'operator', 1, ?)
            """,
            (str(uuid.uuid4()), hash_password("OperatorPass123!"), now_utc().isoformat()),
        )

    app = create_app(settings)
    with TestClient(app) as client:
        yield {
            "client": client,
            "settings": settings,
            "admin_username": "admin",
            "admin_password": "AdminPassword123!",
            "operator_username": "operator",
            "operator_password": "OperatorPass123!",
            "rig01_token": seeded["rig_token"],
        }


def _login(client: TestClient, username: str, password: str) -> str:
    resp = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def test_sqlite_wal_and_schema(master_env) -> None:
    settings: Settings = master_env["settings"]
    conn = sqlite3.connect(str(settings.db_path))
    mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
    assert mode.lower() == "wal"

    tables = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    conn.close()
    assert {
        "users",
        "refresh_tokens",
        "rigs",
        "liveries",
        "deploy_jobs",
        "rig_installed_skins",
    }.issubset(tables)


def test_auth_login_refresh_rotation_logout_and_rbac(master_env) -> None:
    client: TestClient = master_env["client"]

    # Bad password -> 401
    bad = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "wrong-password"},
    )
    assert bad.status_code == 401

    # Valid login -> JWT + HttpOnly refresh cookie
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": master_env["admin_password"]},
    )
    assert login_resp.status_code == 200
    body = login_resp.json()
    assert body["expires_in"] == 900
    assert body["user"]["username"] == "admin"
    assert body["user"]["role"] == "admin"
    token = body["access_token"]

    set_cookie = login_resp.headers.get("set-cookie", "")
    assert "HttpOnly" in set_cookie
    assert "SameSite=strict" in set_cookie or "samesite=strict" in set_cookie.lower()
    old_refresh_cookie = client.cookies.get("refresh_token")
    assert old_refresh_cookie

    # /auth/me works with Bearer JWT
    me_resp = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_resp.status_code == 200
    assert me_resp.json()["username"] == "admin"

    # Rig token must NOT access human routes
    rig_me = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {master_env['rig01_token']}"},
    )
    assert rig_me.status_code == 401

    # Refresh rotates cookie
    refresh_resp = client.post("/api/v1/auth/refresh")
    assert refresh_resp.status_code == 200
    assert refresh_resp.json()["expires_in"] == 900
    new_refresh_cookie = client.cookies.get("refresh_token")
    assert new_refresh_cookie and new_refresh_cookie != old_refresh_cookie

    # Reusing the old revoked refresh cookie must fail
    client.cookies.set("refresh_token", old_refresh_cookie)
    reuse_resp = client.post("/api/v1/auth/refresh")
    assert reuse_resp.status_code == 401

    # Restore valid new cookie, then logout
    client.cookies.set("refresh_token", new_refresh_cookie)
    logout_resp = client.post("/api/v1/auth/logout")
    assert logout_resp.status_code == 204
    assert client.post("/api/v1/auth/refresh").status_code == 401

    # Operator RBAC check
    op_token = _login(client, "operator", master_env["operator_password"])
    forbidden_rig = client.post(
        "/api/v1/rigs",
        json={"id": "rig-02", "name": "Sim Rig #2"},
        headers={"Authorization": f"Bearer {op_token}"},
    )
    assert forbidden_rig.status_code == 403


def test_cars_and_brand_lookup(master_env) -> None:
    client: TestClient = master_env["client"]
    token = _login(client, "operator", master_env["operator_password"])
    headers = {"Authorization": f"Bearer {token}"}

    cars_resp = client.get("/api/v1/cars", headers=headers)
    assert cars_resp.status_code == 200
    cars = cars_resp.json()
    assert isinstance(cars, list)
    abarth = next((c for c in cars if c["car_id"] == "abarth500"), None)
    assert abarth is not None
    assert abarth["display_name"]
    assert "black_red" in abarth["base_skins"]

    lookup_resp = client.post(
        "/api/v1/liveries/lookup-brand",
        json={"company_name": "Spotify", "car_id": "abarth500"},
        headers=headers,
    )
    assert lookup_resp.status_code == 200, lookup_resp.text
    data = lookup_resp.json()
    assert data["brand_name"] == "Spotify"
    assert data["spec"]["skin_folder_name"] == "spotify_racing"
    assert data["logo_preview_url"] and data["logo_preview_url"].startswith("/api/v1/liveries/brand-logos/")

    # Brand logo endpoint requires auth and returns PNG
    assert client.get(data["logo_preview_url"]).status_code == 401
    logo_resp = client.get(data["logo_preview_url"], headers=headers)
    assert logo_resp.status_code == 200
    assert logo_resp.headers["content-type"] == "image/png"
    assert logo_resp.content[:4] == b"\x89PNG"


def test_livery_compile_zip_preview_library_and_delete(master_env) -> None:
    client: TestClient = master_env["client"]
    settings: Settings = master_env["settings"]
    op_token = _login(client, "operator", master_env["operator_password"])
    op_headers = {"Authorization": f"Bearer {op_token}"}

    lookup = client.post(
        "/api/v1/liveries/lookup-brand",
        json={"company_name": "Spotify"},
        headers=op_headers,
    ).json()

    # Compile Mode A brand livery (produces real DDS files + skin.zip + preview.jpg)
    create_resp = client.post(
        "/api/v1/liveries",
        json={"mode": "brand", "spec": lookup["spec"]},
        headers=op_headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    created = create_resp.json()
    livery_id = created["id"]
    assert created["car_id"] == "abarth500"
    assert created["skin_folder_name"] == "spotify_racing"
    assert len(created["zip_sha256"]) == 64
    assert created["preview_url"] == f"/api/v1/liveries/{livery_id}/preview.jpg"

    # Duplicate car_id + skin_folder_name -> 409
    dup_resp = client.post(
        "/api/v1/liveries",
        json={"mode": "brand", "spec": lookup["spec"]},
        headers=op_headers,
    )
    assert dup_resp.status_code == 409

    # Mode B custom livery with art_prompt fallback
    custom_resp = client.post(
        "/api/v1/liveries",
        json={
            "mode": "custom",
            "art_prompt": "geometric neon circuit racing pattern",
            "art_kind": "pattern",
            "spec": {
                "car_id": "abarth500",
                "skin_folder_name": "neon_circuit",
                "skin_name": "Neon Circuit",
                "brand_name": "Neon",
                "primary_color": "#101820",
                "accent_color": "#00E5FF",
                "text_color": "#FFFFFF",
                "plate_text": "NEON01",
            },
        },
        headers=op_headers,
    )
    assert custom_resp.status_code == 201, custom_resp.text

    # Preview requires auth and returns valid JPEG
    assert client.get(created["preview_url"]).status_code == 401
    prev_resp = client.get(created["preview_url"], headers=op_headers)
    assert prev_resp.status_code == 200
    assert prev_resp.headers["content-type"] == "image/jpeg"
    assert prev_resp.content[:2] == b"\xff\xd8"

    # Search library
    lib_resp = client.get("/api/v1/liveries?car_id=abarth500&q=spotify", headers=op_headers)
    assert lib_resp.status_code == 200
    lib_data = lib_resp.json()
    assert lib_data["total"] == 1
    assert lib_data["items"][0]["id"] == livery_id

    # Verify skin.zip exists on disk, has root-level AC files (no wrapper dir), and matches SHA-256
    zip_path = settings.liveries_dir / livery_id / "skin.zip"
    assert zip_path.is_file()
    actual_sha = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    assert actual_sha == created["zip_sha256"]

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
    assert "SkinBase_DEFAULT.dds" in names
    assert "Plate_D.dds" in names
    assert "Plate_NM.dds" in names
    assert "ui_skin.json" in names
    assert "skin.ini" in names
    assert "preview.jpg" in names
    assert all("/" not in name for name in names)

    # Operator cannot delete livery; admin can
    assert client.delete(f"/api/v1/liveries/{livery_id}", headers=op_headers).status_code == 403
    admin_token = _login(client, "admin", master_env["admin_password"])
    del_resp = client.delete(
        f"/api/v1/liveries/{livery_id}",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert del_resp.status_code == 204
    assert not (settings.liveries_dir / livery_id).exists()


def test_rigs_deployments_and_rig_agent_lifecycle(master_env) -> None:
    client: TestClient = master_env["client"]
    settings: Settings = master_env["settings"]
    admin_token = _login(client, "admin", master_env["admin_password"])
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    rig1_token = master_env["rig01_token"]

    # Provision rig-02
    rig2_resp = client.post(
        "/api/v1/rigs",
        json={"id": "rig-02", "name": "Sim Rig #2"},
        headers=admin_headers,
    )
    assert rig2_resp.status_code == 201
    rig2_token = rig2_resp.json()["rig_token"]
    assert rig2_token.startswith("rig_")

    # Compile a livery
    livery = client.post(
        "/api/v1/liveries",
        json={
            "mode": "brand",
            "spec": {
                "car_id": "abarth500",
                "skin_folder_name": "test_team",
                "skin_name": "Test Team",
                "brand_name": "Test",
                "primary_color": "#111111",
                "accent_color": "#E10600",
                "text_color": "#FFFFFF",
            },
        },
        headers=admin_headers,
    ).json()

    # Deploy to all rigs (rig-01 + rig-02)
    dep_resp = client.post(
        "/api/v1/deployments",
        json={"livery_id": livery["id"], "target": "all"},
        headers=admin_headers,
    )
    assert dep_resp.status_code == 202
    jobs = dep_resp.json()["jobs"]
    assert {j["rig_id"] for j in jobs} == {"rig-01", "rig-02"}

    # Rig 1 heartbeat -> status becomes online, pending_jobs == 1
    hb_resp = client.post(
        "/api/v1/rig-agent/heartbeat",
        json={"ac_cars_dir": "C:\\AC\\content\\cars", "writable_ok": True, "installed_skins": []},
        headers={"Authorization": f"Bearer {rig1_token}"},
    )
    assert hb_resp.status_code == 200
    assert hb_resp.json()["pending_jobs"] == 1

    # Rig 1 fetches next job (only sees rig-01's job)
    next_resp = client.get(
        "/api/v1/rig-agent/jobs/next",
        headers={"Authorization": f"Bearer {rig1_token}"},
    )
    assert next_resp.status_code == 200
    job1 = next_resp.json()["job"]
    assert job1["action"] == "install"
    assert job1["livery_id"] == livery["id"]
    assert job1["zip_sha256"] == livery["zip_sha256"]

    # Rig 2 CANNOT update Rig 1's job status
    cross_resp = client.post(
        f"/api/v1/rig-agent/jobs/{job1['id']}/status",
        json={"status": "installed"},
        headers={"Authorization": f"Bearer {rig2_token}"},
    )
    assert cross_resp.status_code == 404

    # Rig 1 downloads skin.zip with Bearer header and checks X-Content-SHA256
    zip_resp = client.get(
        job1["download_path"],
        headers={"Authorization": f"Bearer {rig1_token}"},
    )
    assert zip_resp.status_code == 200
    assert zip_resp.headers["x-content-sha256"] == livery["zip_sha256"]
    assert hashlib.sha256(zip_resp.content).hexdigest() == livery["zip_sha256"]
    with zipfile.ZipFile(io.BytesIO(zip_resp.content), "r") as zf:
        assert "SkinBase_DEFAULT.dds" in zf.namelist()

    # Rig 1 reports downloading -> installed
    assert client.post(
        f"/api/v1/rig-agent/jobs/{job1['id']}/status",
        json={"status": "downloading"},
        headers={"Authorization": f"Bearer {rig1_token}"},
    ).status_code == 200
    assert client.post(
        f"/api/v1/rig-agent/jobs/{job1['id']}/status",
        json={"status": "installed"},
        headers={"Authorization": f"Bearer {rig1_token}"},
    ).status_code == 200

    # No more jobs for Rig 1 -> 204
    assert client.get(
        "/api/v1/rig-agent/jobs/next",
        headers={"Authorization": f"Bearer {rig1_token}"},
    ).status_code == 204

    # GET /rigs shows rig-01 online with installed_count=1 and rig-02 offline
    rigs_list = client.get("/api/v1/rigs", headers=admin_headers).json()
    rig1_info = next(r for r in rigs_list if r["id"] == "rig-01")
    rig2_info = next(r for r in rigs_list if r["id"] == "rig-02")
    assert rig1_info["status"] == "online"
    assert rig1_info["writable_ok"] is True
    assert rig1_info["installed_count"] == 1
    assert rig2_info["status"] == "offline"

    # Simulate stale heartbeat (>30s old) -> status computes as offline
    stale_time = (now_utc() - timedelta(seconds=45)).isoformat()
    with get_conn(settings.db_path) as conn:
        conn.execute("UPDATE rigs SET last_seen_at = ? WHERE id = 'rig-01'", (stale_time,))
    rigs_stale = client.get("/api/v1/rigs", headers=admin_headers).json()
    assert next(r for r in rigs_stale if r["id"] == "rig-01")["status"] == "offline"

    # Remove skin from rig-01
    rem_resp = client.post(
        "/api/v1/deployments/remove",
        json={"car_id": "abarth500", "skin_folder_name": "test_team", "target": ["rig-01"]},
        headers=admin_headers,
    )
    assert rem_resp.status_code == 202
    rem_job = client.get(
        "/api/v1/rig-agent/jobs/next",
        headers={"Authorization": f"Bearer {rig1_token}"},
    ).json()["job"]
    assert rem_job["action"] == "remove"
    assert client.post(
        f"/api/v1/rig-agent/jobs/{rem_job['id']}/status",
        json={"status": "removed"},
        headers={"Authorization": f"Bearer {rig1_token}"},
    ).status_code == 200

    rigs_after_remove = client.get("/api/v1/rigs", headers=admin_headers).json()
    assert next(r for r in rigs_after_remove if r["id"] == "rig-01")["installed_count"] == 0

    # Heartbeat reconciles installed_skins and GET /deployments?rig_id=rig-01 filters jobs
    hb_sync = client.post(
        "/api/v1/rig-agent/heartbeat",
        json={
            "ac_cars_dir": "C:\\AC\\content\\cars",
            "writable_ok": True,
            "installed_skins": [
                {
                    "car_id": "abarth500",
                    "skin_folder_name": "test_team",
                    "zip_sha256": livery["zip_sha256"],
                }
            ],
        },
        headers={"Authorization": f"Bearer {rig1_token}"},
    )
    assert hb_sync.status_code == 200
    rigs_after_hb = client.get("/api/v1/rigs", headers=admin_headers).json()
    assert next(r for r in rigs_after_hb if r["id"] == "rig-01")["installed_count"] == 1

    rig1_deps = client.get("/api/v1/deployments?rig_id=rig-01&limit=10", headers=admin_headers)
    assert rig1_deps.status_code == 200
    assert all(j["rig_id"] == "rig-01" for j in rig1_deps.json())
    assert len(rig1_deps.json()) >= 2

    # Token rotation immediately invalidates old token
    rot_resp = client.post("/api/v1/rigs/rig-01/rotate-token", headers=admin_headers)
    assert rot_resp.status_code == 200
    new_rig1_token = rot_resp.json()["rig_token"]
    assert new_rig1_token != rig1_token
    assert (
        client.get(
            "/api/v1/rig-agent/jobs/next",
            headers={"Authorization": f"Bearer {rig1_token}"},
        ).status_code
        == 401
    )
    assert (
        client.get(
            "/api/v1/rig-agent/jobs/next",
            headers={"Authorization": f"Bearer {new_rig1_token}"},
        ).status_code
        == 204
    )


def test_seed_cli_invocation(tmp_path: Path) -> None:
    data_dir = tmp_path / "cli_seed_data"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.master.seed",
            "--data-dir",
            str(data_dir),
            "--username",
            "seedadmin",
            "--password",
            "SeedPass123!",
        ],
        cwd=str(HACKATHON_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Admin user 'seedadmin': created" in proc.stdout
    assert "Rig 'rig-01' (Sim Rig #1): created" in proc.stdout
    assert "Rig Bearer Token (shown once): rig_" in proc.stdout
