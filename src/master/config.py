"""Configuration for the Master Box FastAPI backend."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env", override=False)


def _resolve_jwt_secret(data_dir: Path, explicit: Optional[str] = None) -> str:
    if explicit:
        return explicit
    env_secret = (os.environ.get("MASTER_JWT_SECRET") or os.environ.get("JWT_SECRET") or "").strip()
    if env_secret:
        return env_secret

    secret_file = data_dir / ".jwt_secret"
    data_dir.mkdir(parents=True, exist_ok=True)
    if secret_file.is_file():
        stored = secret_file.read_text(encoding="utf-8").strip()
        if stored:
            return stored

    generated = secrets.token_urlsafe(48)
    secret_file.write_text(generated + "\n", encoding="utf-8")
    try:
        os.chmod(secret_file, 0o600)
    except OSError:
        pass
    return generated


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    db_path: Path
    liveries_dir: Path
    brand_logos_dir: Path
    ac_cars_dir: Optional[Path]
    jwt_secret: str
    jwt_algorithm: str = "HS256"
    access_token_expire_seconds: int = 900
    refresh_token_expire_days: int = 7
    cookie_secure_mode: str = "auto"
    cors_origins: tuple[str, ...] = (
        "http://localhost:4200",
        "http://127.0.0.1:4200",
    )

    @classmethod
    def from_env(
        cls,
        *,
        data_dir: Optional[str | Path] = None,
        ac_cars_dir: Optional[str | Path] = None,
        jwt_secret: Optional[str] = None,
        cookie_secure_mode: Optional[str] = None,
    ) -> "Settings":
        raw_data_dir = str(data_dir) if data_dir is not None else os.environ.get("MASTER_DATA_DIR", "").strip()
        resolved_data_dir = Path(raw_data_dir).resolve() if raw_data_dir else (REPO_ROOT / "master_data")
        resolved_data_dir.mkdir(parents=True, exist_ok=True)

        liveries_dir = resolved_data_dir / "liveries"
        liveries_dir.mkdir(parents=True, exist_ok=True)

        brand_logos_dir = resolved_data_dir / "brand_logos"
        brand_logos_dir.mkdir(parents=True, exist_ok=True)

        raw_ac_dir = (
            str(ac_cars_dir).strip()
            if ac_cars_dir is not None
            else os.environ.get("AC_CARS_DIR", "").strip()
        )
        resolved_ac_dir = Path(raw_ac_dir) if raw_ac_dir else None

        raw_cors = os.environ.get("MASTER_CORS_ORIGINS", "").strip()
        if raw_cors:
            cors_origins = tuple(o.strip() for o in raw_cors.split(",") if o.strip())
        else:
            cors_origins = (
                "http://localhost:4200",
                "http://127.0.0.1:4200",
            )

        secure_mode = (
            cookie_secure_mode
            or os.environ.get("MASTER_COOKIE_SECURE", "auto").strip().lower()
            or "auto"
        )

        return cls(
            data_dir=resolved_data_dir,
            db_path=resolved_data_dir / "app.db",
            liveries_dir=liveries_dir,
            brand_logos_dir=brand_logos_dir,
            ac_cars_dir=resolved_ac_dir,
            jwt_secret=_resolve_jwt_secret(resolved_data_dir, explicit=jwt_secret),
            cookie_secure_mode=secure_mode,
            cors_origins=cors_origins,
        )
