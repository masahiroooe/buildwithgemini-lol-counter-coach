"""Catalog サービス API（単体起動可: python -m app.api.catalog_api）。"""

from __future__ import annotations

import os

from fastapi import APIRouter, FastAPI

from app.api import install_error_handlers
from app.config import AppConfig, load_config
from app.data.ddragon import DataDragonClient
from app.data.store import LocalStore
from app.models import PatchCheckResponse
from app.services.catalog_service import CatalogService

CATALOG_ROUTES: list[tuple[str, list[str]]] = [
    ("/api/champions", ["GET"]),
    ("/api/patch/check", ["POST"]),
]


def build_catalog_router(service: CatalogService) -> APIRouter:
    router = APIRouter(tags=["catalog"])

    @router.get("/api/champions")
    def list_champions() -> dict:
        return service.list_champions_payload()

    @router.post("/api/patch/check", response_model=PatchCheckResponse)
    def check_patch() -> PatchCheckResponse:
        return service.check_patch()

    return router


def create_catalog_app(
    *,
    config: AppConfig | None = None,
    ddragon: DataDragonClient | None = None,
    store: LocalStore | None = None,
) -> FastAPI:
    cfg = config or load_config()
    dd = ddragon or DataDragonClient(
        cache_dir=cfg.ddragon_cache_dir,
        ttl_hours=cfg.patch_check_ttl_hours,
        timeout_sec=cfg.ddragon_timeout_sec,
    )
    st = store or LocalStore(db_path=cfg.db_path, ai_cache_ttl_days=cfg.ai_cache_ttl_days)
    svc = CatalogService(config=cfg, ddragon=dd, store=st)

    app = FastAPI(title="LoL Counter Coach - Catalog Service", version="0.3.0")
    install_error_handlers(app)
    app.include_router(build_catalog_router(svc))
    return app


if __name__ == "__main__":
    import uvicorn

    cfg = load_config()
    port = int(os.environ.get("CATALOG_SERVICE_PORT", "8081"))
    uvicorn.run(create_catalog_app(config=cfg), host=cfg.host, port=port)
