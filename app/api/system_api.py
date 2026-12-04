"""システムヘルスチェック・ローカル停止エンドポイント。"""

from __future__ import annotations

import os
import signal
import threading
from collections.abc import Callable

from fastapi import APIRouter, HTTPException, Request

from app.config import AppConfig
from app.data.ddragon import DataDragonClient
from app.data.store import LocalStore


def build_system_router(
    *,
    config: AppConfig,
    ddragon: DataDragonClient,
    store: LocalStore,
    shutdown_hook: Callable[[], None] | None = None,
) -> APIRouter:
    router = APIRouter(tags=["system"])

    @router.get("/api/health")
    def health() -> dict:
        active_key, source, label, _ = store.resolve_active_api_key(
            env_key=config.gemini_api_key
        )
        return {
            "status": "ok",
            "latest_patch": ddragon.latest_patch,
            "ai_configured": bool(active_key),
            "active_token_source": source,
            "active_token_label": label,
            "model": config.gemini_model,
            "service_urls": {
                "catalog": config.catalog_service_url or "in-process",
                "profile": config.profile_service_url or "in-process",
                "draft": config.draft_service_url or "in-process",
                "coach": config.coach_service_url or "in-process",
            },
        }

    @router.post("/api/server/shutdown")
    def shutdown_server(request: Request) -> dict[str, str]:
        """ローカル接続からのみ受け付ける安全なサーバー停止エンドポイント。"""
        client_host = request.client.host if request.client else ""
        if client_host not in ("127.0.0.1", "::1", "localhost", "testclient"):
            raise HTTPException(
                status_code=403,
                detail="ローカルPCからのリクエストのみサーバーを停止できます。",
            )

        if shutdown_hook is not None:
            shutdown_hook()
        else:

            def _terminate() -> None:
                os.kill(os.getpid(), signal.SIGTERM)

            threading.Timer(0.25, _terminate).start()

        return {"status": "shutting_down"}

    return router
