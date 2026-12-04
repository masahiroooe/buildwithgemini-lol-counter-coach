"""個人PCローカル実行向けの統合ゲートウェイ / BFF サーバー。

既定では全4サービス（catalog / profile / draft / coach）を同一プロセス内で実行する。
環境変数 `*_SERVICE_URL` が設定されたサービスは、別プロセス・別ポートの独立サービスへ
HTTPプロキシ転送へ自動切替される。
"""

from __future__ import annotations

import atexit
import os
from collections.abc import Callable

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles

from app.api import install_error_handlers
from app.api.catalog_api import CATALOG_ROUTES, build_catalog_router
from app.api.coach_api import COACH_ROUTES, build_coach_router
from app.api.draft_api import DRAFT_ROUTES, build_draft_router
from app.api.profile_api import PROFILE_ROUTES, build_profile_router
from app.api.proxy import HttpForwarder, create_proxy_router
from app.api.system_api import build_system_router
from app.coach.ai_service import GeminiCoachService
from app.coach.router import CoachRouter
from app.config import AppConfig, load_config
from app.data.ddragon import DataDragonClient
from app.data.store import LocalStore
from app.services import CatalogService, CoachService, DraftService, ProfileService


def create_app(
    *,
    config: AppConfig | None = None,
    ddragon: DataDragonClient | None = None,
    store: LocalStore | None = None,
    ai_service: GeminiCoachService | None = None,
    shutdown_hook: Callable[[], None] | None = None,
    proxy_forwarder: HttpForwarder | None = None,
) -> FastAPI:
    """テスト時の依存性注入と分離サービスプロキシの両方に対応したアプリファクトリ。"""
    cfg = config or load_config()
    dd = ddragon or DataDragonClient(
        cache_dir=cfg.ddragon_cache_dir,
        ttl_hours=cfg.patch_check_ttl_hours,
        timeout_sec=cfg.ddragon_timeout_sec,
    )
    st = store or LocalStore(
        db_path=cfg.db_path,
        ai_cache_ttl_days=cfg.ai_cache_ttl_days,
    )
    ai = ai_service or GeminiCoachService(config=cfg, store=st)
    coach_router = CoachRouter(ddragon=dd, store=st, ai_service=ai)

    catalog_svc = CatalogService(config=cfg, ddragon=dd, store=st)
    profile_svc = ProfileService(config=cfg, store=st, resolver=dd.resolver)
    draft_svc = DraftService(store=st, resolver=dd.resolver)
    coach_svc = CoachService(ddragon=dd, store=st, router=coach_router)

    fastapi_app = FastAPI(
        title="LoL Counter Coach (Local Gateway)",
        description="0トークン定型処理優先・サービス分離対応のLoLカウンターコーチ",
        version="0.3.0",
    )

    fastapi_app.state.config = cfg
    fastapi_app.state.ddragon = dd
    fastapi_app.state.store = st
    fastapi_app.state.router = coach_router
    fastapi_app.state.services = {
        "catalog": catalog_svc,
        "profile": profile_svc,
        "draft": draft_svc,
        "coach": coach_svc,
    }

    install_error_handlers(fastapi_app)

    @fastapi_app.middleware("http")
    async def _no_cache_local_assets(request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path == "/" or path.endswith((".html", ".js", ".css")):
            response.headers["Cache-Control"] = "no-store"
        return response

    # システム共通ルート（health / shutdown）
    fastapi_app.include_router(
        build_system_router(
            config=cfg, ddragon=dd, store=st, shutdown_hook=shutdown_hook
        )
    )

    # ドメインサービス：URL指定があればHTTPプロキシ、未指定ならインプロセス直結
    fastapi_app.include_router(
        create_proxy_router(CATALOG_ROUTES, cfg.catalog_service_url, forwarder=proxy_forwarder)
        if cfg.catalog_service_url
        else build_catalog_router(catalog_svc)
    )
    fastapi_app.include_router(
        create_proxy_router(PROFILE_ROUTES, cfg.profile_service_url, forwarder=proxy_forwarder)
        if cfg.profile_service_url
        else build_profile_router(profile_svc)
    )
    fastapi_app.include_router(
        create_proxy_router(DRAFT_ROUTES, cfg.draft_service_url, forwarder=proxy_forwarder)
        if cfg.draft_service_url
        else build_draft_router(draft_svc)
    )
    fastapi_app.include_router(
        create_proxy_router(COACH_ROUTES, cfg.coach_service_url, forwarder=proxy_forwarder)
        if cfg.coach_service_url
        else build_coach_router(coach_svc)
    )

    # 静的フロントエンド配信（ディレクトリが存在する場合のみマウント）
    if cfg.frontend_static_dir.exists():
        fastapi_app.mount(
            "/",
            StaticFiles(directory=cfg.frontend_static_dir, html=True),
            name="static",
        )

    return fastapi_app


def _write_pid_file(cfg: AppConfig) -> None:
    pid_path = cfg.data_dir / "server.pid"
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    pid_path.write_text(str(os.getpid()), encoding="utf-8")

    def _cleanup() -> None:
        try:
            if pid_path.exists() and pid_path.read_text(encoding="utf-8").strip() == str(os.getpid()):
                pid_path.unlink()
        except OSError:
            pass

    atexit.register(_cleanup)


def _run() -> None:
    import uvicorn

    cfg = load_config()
    _write_pid_file(cfg)
    uvicorn.run(
        "app.server:app",
        host=cfg.host,
        port=cfg.port,
        reload=False,
    )


app = create_app()

if __name__ == "__main__":
    _run()
