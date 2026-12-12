"""FastAPI application factory for the Master Box backend."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import Settings
from .db import init_db
from .routers import auth, cars, deployments, liveries, rig_agent, rigs


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    resolved_settings = settings or Settings.from_env()
    init_db(resolved_settings.db_path)

    app = FastAPI(
        title="AC Livery Master Box API",
        version="1.0.0",
        docs_url="/api/v1/docs",
        openapi_url="/api/v1/openapi.json",
    )
    app.state.settings = resolved_settings

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved_settings.cors_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["X-Content-SHA256"],
    )

    api_v1 = APIRouter(prefix="/api/v1")

    @api_v1.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    api_v1.include_router(auth.router)
    api_v1.include_router(cars.router)
    api_v1.include_router(liveries.router)
    api_v1.include_router(rigs.router)
    api_v1.include_router(deployments.router)
    api_v1.include_router(rig_agent.router)

    app.include_router(api_v1)
    return app


app = create_app()
