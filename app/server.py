"""個人PCローカル実行向けの一本化FastAPIサーバー（REST API + 静的フロントエンド配信）。"""

from __future__ import annotations

import atexit
import os
import signal
import threading
from collections.abc import Callable

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.staticfiles import StaticFiles

from app.coach.ai_service import GeminiCoachService
from app.coach.router import CoachRouter
from app.config import AppConfig, load_config
from app.data.ddragon import DataDragonClient
from app.data.store import LocalStore
from app.models import (
    ApiKeyCreateRequest,
    ApiKeyListResponse,
    ApiKeyModeRequest,
    ChampionOverviewResponse,
    CoachRequest,
    CoachResponse,
    MatchupRecord,
    MatchupUpsertRequest,
    PatchCheckResponse,
    RoleType,
    TokenStatusResponse,
    TokenUsageSummary,
    UserProfile,
    UserProfileUpdate,
)


def create_app(
    *,
    config: AppConfig | None = None,
    ddragon: DataDragonClient | None = None,
    store: LocalStore | None = None,
    ai_service: GeminiCoachService | None = None,
    shutdown_hook: Callable[[], None] | None = None,
) -> FastAPI:
    """テスト時の依存性注入にも対応したFastAPIアプリケーションファクトリ。"""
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
    router = CoachRouter(ddragon=dd, store=st, ai_service=ai)

    fastapi_app = FastAPI(
        title="LoL Counter Coach (Local)",
        description="0トークン定型処理優先・最小トークンAI分析の個人PC向けLoLカウンターコーチ",
        version="0.2.0",
    )

    fastapi_app.state.config = cfg
    fastapi_app.state.ddragon = dd
    fastapi_app.state.store = st
    fastapi_app.state.router = router

    @fastapi_app.get("/api/health")
    def health() -> dict:
        active_key, source, label, _ = st.resolve_active_api_key(
            env_key=cfg.gemini_api_key
        )
        return {
            "status": "ok",
            "latest_patch": dd.latest_patch,
            "ai_configured": bool(active_key),
            "active_token_source": source,
            "active_token_label": label,
            "model": cfg.gemini_model,
        }

    @fastapi_app.get("/api/champions")
    def list_champions() -> dict:
        champions = dd.list_champions()
        registered_ids = {m.champion_id for m in st.list_matchups()}
        active_key, _, _, _ = st.resolve_active_api_key(env_key=cfg.gemini_api_key)
        return {
            "latest_patch": dd.latest_patch,
            "previous_patch": dd.previous_patch,
            "last_checked_at": dd.last_checked_at,
            "ai_configured": bool(active_key),
            "registered_matchup_ids": sorted(registered_ids),
            "champions": [c.model_dump() for c in champions],
        }

    @fastapi_app.post("/api/patch/check", response_model=PatchCheckResponse)
    def check_patch() -> PatchCheckResponse:
        return dd.check_patch(force=True)

    @fastapi_app.get("/api/champions/{query}", response_model=ChampionOverviewResponse)
    def get_champion_overview(
        query: str,
        role: RoleType | None = Query(default=None),
        my_champion: str | None = Query(default=None),
    ) -> ChampionOverviewResponse:
        overview = router.get_champion_overview(
            query, role=role, my_champion_query=my_champion
        )
        if overview is None:
            raise HTTPException(
                status_code=404,
                detail=f"チャンピオン '{query}' が見つかりませんでした。",
            )
        return overview

    @fastapi_app.put("/api/matchups/{champion_id}", response_model=MatchupRecord)
    def upsert_matchup(
        champion_id: str,
        payload: MatchupUpsertRequest,
    ) -> MatchupRecord:
        resolved = dd.resolver.resolve(champion_id) or champion_id.strip().lower()
        proper = dd.resolver.proper_id(resolved)
        record = MatchupRecord(
            champion_id=resolved,
            champion_name=payload.champion_name or proper,
            lane=payload.lane,
            recommended_counters=payload.recommended_counters,
            counter_reasons=payload.counter_reasons,
            do_not_pick=payload.do_not_pick,
            do_not_pick_reasons=payload.do_not_pick_reasons,
            playstyle_tips=payload.playstyle_tips,
            source="user",
            patch_version=dd.latest_patch,
        )
        return st.upsert_matchup(record)

    @fastapi_app.post("/api/matchups/{champion_id}/refresh", response_model=CoachResponse)
    def refresh_matchup(
        champion_id: str,
        role: RoleType | None = Query(default=None),
        use_web_search: bool = Query(default=False),
    ) -> CoachResponse:
        return router.refresh_matchup(
            champion_id, role_hint=role, use_web_search=use_web_search
        )

    @fastapi_app.get("/api/profile", response_model=UserProfile)
    def get_profile() -> UserProfile:
        return st.get_profile()

    @fastapi_app.put("/api/profile", response_model=UserProfile)
    def update_profile(payload: UserProfileUpdate) -> UserProfile:
        # チャンピオン名が日本語等で渡されても正規のIDへ統一する
        normalized_pools = None
        if payload.role_pools is not None:
            normalized_pools = {
                role: [
                    dd.resolver.resolve(c) or c.strip().lower()
                    for c in champs
                    if c.strip()
                ]
                for role, champs in payload.role_pools.items()
            }
        normalized_opponents = None
        if payload.role_opponents is not None:
            normalized_opponents = {
                role: [
                    dd.resolver.resolve(c) or c.strip().lower()
                    for c in champs
                    if c.strip()
                ]
                for role, champs in payload.role_opponents.items()
            }
        clean_update = payload.model_copy(
            update={
                "role_pools": normalized_pools,
                "role_opponents": normalized_opponents,
            }
        )
        return st.update_profile(clean_update)

    @fastapi_app.get("/api/usage", response_model=TokenUsageSummary)
    def get_usage() -> TokenUsageSummary:
        return st.get_token_usage_summary()

    @fastapi_app.get("/api/settings/status", response_model=TokenStatusResponse)
    def get_settings_status() -> TokenStatusResponse:
        token_info = st.list_api_keys(env_key=cfg.gemini_api_key)
        return TokenStatusResponse(
            ai_configured=token_info.active_source != "none",
            active_token_source=token_info.active_source,
            active_token_label=token_info.active_label,
            active_token_masked=token_info.active_masked,
            model=cfg.gemini_model,
            patch_check_ttl_hours=cfg.patch_check_ttl_hours,
            ai_cache_ttl_days=cfg.ai_cache_ttl_days,
            ai_cache_count=st.count_ai_cache(),
            matchup_count=st.count_matchups(),
            usage=st.get_token_usage_summary(),
        )

    @fastapi_app.get("/api/tokens", response_model=ApiKeyListResponse)
    def list_tokens() -> ApiKeyListResponse:
        return st.list_api_keys(env_key=cfg.gemini_api_key)

    @fastapi_app.post("/api/tokens", response_model=ApiKeyListResponse)
    def add_token(payload: ApiKeyCreateRequest) -> ApiKeyListResponse:
        try:
            return st.add_api_key(
                label=payload.label,
                api_key=payload.api_key,
                activate=payload.activate,
                env_key=cfg.gemini_api_key,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @fastapi_app.post("/api/tokens/{key_id}/activate", response_model=ApiKeyListResponse)
    def activate_token(key_id: str) -> ApiKeyListResponse:
        result = st.activate_api_key(key_id, env_key=cfg.gemini_api_key)
        if result is None:
            raise HTTPException(status_code=404, detail="指定されたトークンが見つかりません。")
        return result

    @fastapi_app.post("/api/tokens/mode", response_model=ApiKeyListResponse)
    def set_token_mode(payload: ApiKeyModeRequest) -> ApiKeyListResponse:
        return st.set_api_key_mode(payload.mode, env_key=cfg.gemini_api_key)

    @fastapi_app.delete("/api/tokens/{key_id}", response_model=ApiKeyListResponse)
    def delete_token(key_id: str) -> ApiKeyListResponse:
        result = st.delete_api_key(key_id, env_key=cfg.gemini_api_key)
        if result is None:
            raise HTTPException(status_code=404, detail="指定されたトークンが見つかりません。")
        return result

    @fastapi_app.post("/api/cache/purge")
    def purge_cache() -> dict[str, int]:
        deleted = st.purge_expired_cache()
        return {"deleted": deleted}

    @fastapi_app.delete("/api/cache")
    def clear_cache() -> dict[str, int]:
        deleted = st.clear_all_ai_cache()
        return {"deleted": deleted}

    @fastapi_app.post("/api/coach", response_model=CoachResponse)
    def coach(req: CoachRequest) -> CoachResponse:
        return router.handle_coach_request(req)

    @fastapi_app.post("/api/server/shutdown")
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
