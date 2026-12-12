"""CLI to seed initial admin user and rig-01 token in the Master Box SQLite DB."""

from __future__ import annotations

import argparse
import os
import secrets
import uuid
from typing import Optional

from .config import Settings
from .db import get_conn, init_db, now_iso
from .security import generate_rig_token, hash_password, sha256_hex


def seed_database(
    settings: Settings,
    *,
    username: str = "admin",
    password: Optional[str] = None,
    rig_id: str = "rig-01",
    rig_name: str = "Sim Rig #1",
    rotate_rig_token: bool = False,
) -> dict[str, Optional[str]]:
    init_db(settings.db_path)
    created_password: Optional[str] = None
    created_rig_token: Optional[str] = None

    with get_conn(settings.db_path) as conn:
        user_row = conn.execute(
            "SELECT id, username FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        if user_row is None:
            resolved_pw = password or os.environ.get("MASTER_ADMIN_PASSWORD", "").strip()
            if not resolved_pw:
                resolved_pw = secrets.token_urlsafe(16)
            created_password = resolved_pw
            user_id = str(uuid.uuid4())
            conn.execute(
                """
                INSERT INTO users (id, username, password_hash, role, is_active, created_at)
                VALUES (?, ?, ?, 'admin', 1, ?)
                """,
                (user_id, username, hash_password(resolved_pw), now_iso()),
            )
            user_status = "created"
        else:
            user_id = str(user_row["id"])
            if password:
                conn.execute(
                    "UPDATE users SET password_hash = ?, is_active = 1 WHERE id = ?",
                    (hash_password(password), user_id),
                )
                created_password = password
                user_status = "updated_password"
            else:
                user_status = "exists"

        rig_row = conn.execute("SELECT id FROM rigs WHERE id = ?", (rig_id,)).fetchone()
        if rig_row is None:
            raw_token = generate_rig_token()
            created_rig_token = raw_token
            conn.execute(
                """
                INSERT INTO rigs (id, name, token_hash, writable_ok, status, created_at)
                VALUES (?, ?, ?, 0, 'offline', ?)
                """,
                (rig_id, rig_name, sha256_hex(raw_token), now_iso()),
            )
            rig_status = "created"
        elif rotate_rig_token:
            raw_token = generate_rig_token()
            created_rig_token = raw_token
            conn.execute(
                "UPDATE rigs SET token_hash = ? WHERE id = ?",
                (sha256_hex(raw_token), rig_id),
            )
            rig_status = "rotated"
        else:
            rig_status = "exists"

    return {
        "db_path": str(settings.db_path),
        "user_id": user_id,
        "username": username,
        "user_status": user_status,
        "password": created_password,
        "rig_id": rig_id,
        "rig_name": rig_name,
        "rig_status": rig_status,
        "rig_token": created_rig_token,
    }


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Seed Master Box admin user and initial rig token.")
    parser.add_argument("--data-dir", default=None, help="Override MASTER_DATA_DIR")
    parser.add_argument("--username", default=os.environ.get("MASTER_ADMIN_USER", "admin"))
    parser.add_argument("--password", default=None, help="Admin password (defaults to MASTER_ADMIN_PASSWORD or random)")
    parser.add_argument("--rig-id", default="rig-01")
    parser.add_argument("--rig-name", default="Sim Rig #1")
    parser.add_argument("--rotate-rig-token", action="store_true", help="Rotate rig token if rig already exists")
    args = parser.parse_args(argv)

    settings = Settings.from_env(data_dir=args.data_dir)
    result = seed_database(
        settings,
        username=args.username,
        password=args.password,
        rig_id=args.rig_id,
        rig_name=args.rig_name,
        rotate_rig_token=args.rotate_rig_token,
    )

    print(f"Master Box DB: {result['db_path']}")
    print(f"Admin user '{result['username']}': {result['user_status']}")
    if result["password"] is not None:
        print(f"Admin password: {result['password']}")
    print(f"Rig '{result['rig_id']}' ({result['rig_name']}): {result['rig_status']}")
    if result["rig_token"] is not None:
        print(f"Rig Bearer Token (shown once): {result['rig_token']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
