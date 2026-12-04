"""Coach & Matchup サービス API（単体起動可: python -m app.api.coach_api）。"""

from __future__ import annotations

import os

from fastapi import APIRouter, FastAPI, Query

from app.api import install_error_handlers
from app.coach.ai_service import GeminiCoachService
from app.coach.router import CoachRouter
from app.config import AppConfig, load_config
from app.data.ddragon import DataDragonClient
from app.data.store import LocalStore
from app.models import (
    ChampionOverviewResponse,
    CoachRequest,
    CoachResponse,
    DraftStrategyRequest,
    DraftStrategyResponse,
    MatchupRecord,
    MatchupUpsertRequest,
    RoleType,
)
from app.services.coach_service import CoachService

COACH_ROUTES: list[tuple[str, list[str]]] = [
    ("/api/champions/{query}", ["GET"]),
    ("/api/matchups/{champion_id}", ["PUT"]),
    ("/api/matchups/{champion_id}/refresh", ["POST"]),
    ("/api/coach", ["POST"]),
    ("/api/draft/strategy", ["POST"]),
]


def build_coach_router(service: CoachService) -> APIRouter:
    router = APIRouter(tags=["coach"])

    @router.get("/api/champions/{query}", response_model=ChampionOverviewResponse)
    def get_champion_overview(
        query: str,
        role: RoleType | None = Query(default=None),
        my_champion: str | None = Query(default=None),
    ) -> ChampionOverviewResponse:
        return service.get_champion_overview(query, role=role, my_champion=my_champion)

    @router.put("/api/matchups/{champion_id}", response_model=MatchupRecord)
    def upsert_matchup(
        champion_id: str,
        payload: MatchupUpsertRequest,
    ) -> MatchupRecord:
        return service.upsert_matchup(champion_id, payload)

    @router.post("/api/matchups/{champion_id}/refresh", response_model=CoachResponse)
    def refresh_matchup(
        champion_id: str,
        role: RoleType | None = Query(default=None),
        use_web_search: bool = Query(default=False),
    ) -> CoachResponse:
        return service.refresh_matchup(
            champion_id, role=role, use_web_search=use_web_search
        )

    @router.post("/api/coach", response_model=CoachResponse)
    def coach(req: CoachRequest) -> CoachResponse:
        return service.coach(req)

    @router.post("/api/draft/strategy", response_model=DraftStrategyResponse)
    def draft_strategy(req: DraftStrategyRequest) -> DraftStrategyResponse:
        return service.suggest_draft_strategy(req)

    return router


def create_coach_app(
    *,
    config: AppConfig | None = None,
    ddragon: DataDragonClient | None = None,
    store: LocalStore | None = None,
    ai_service: GeminiCoachService | None = None,
) -> FastAPI:
    cfg = config or load_config()
    dd = ddragon or DataDragonClient(
        cache_dir=cfg.ddragon_cache_dir,
        ttl_hours=cfg.patch_check_ttl_hours,
        timeout_sec=cfg.ddragon_timeout_sec,
    )
    st = store or LocalStore(db_path=cfg.db_path, ai_cache_ttl_days=cfg.ai_cache_ttl_days)
    ai = ai_service or GeminiCoachService(config=cfg, store=st)
    coach_router = CoachRouter(ddragon=dd, store=st, ai_service=ai)
    svc = CoachService(ddragon=dd, store=st, router=coach_router)

    app = FastAPI(title="LoL Counter Coach - Coach Service", version="0.3.0")
    install_error_handlers(app)
    app.include_router(build_coach_router(svc))
    return app


if __name__ == "__main__":
    import uvicorn

    cfg = load_config()
    port = int(os.environ.get("COACH_SERVICE_PORT", "8084"))
    uvicorn.run(create_coach_app(config=cfg), host=cfg.host, port=port)
