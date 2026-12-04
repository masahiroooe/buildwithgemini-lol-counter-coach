"""5v5 チーム編成（Draft）サービス API（単体起動可: python -m app.api.draft_api）。"""

from __future__ import annotations

import os

from fastapi import APIRouter, FastAPI, Query

from app.api import install_error_handlers
from app.config import AppConfig, load_config
from app.data.champion_resolver import ChampionResolver
from app.data.ddragon import DataDragonClient
from app.data.store import LocalStore
from app.models import (
    DraftApplyTeamRequest,
    DraftLocalInsights,
    DraftSwapRequest,
    RoleType,
    TeamDraft,
    TeamDraftUpdate,
    TeamPreset,
    TeamPresetListResponse,
    TeamPresetUpsert,
    TeamSlotItem,
    TeamSlotListResponse,
    TeamSlotSaveRequest,
)
from app.services.draft_service import DraftService

DRAFT_ROUTES: list[tuple[str, list[str]]] = [
    ("/api/teams/slots", ["GET"]),
    ("/api/teams/slots/{slot_number}", ["PUT"]),
    ("/api/teams", ["GET", "POST"]),
    ("/api/teams/{team_id}", ["PUT", "DELETE"]),
    ("/api/draft", ["GET", "PUT"]),
    ("/api/draft/apply-team", ["POST"]),
    ("/api/draft/swap-sides", ["POST"]),
    ("/api/draft/swap", ["POST"]),
    ("/api/draft/reset", ["POST"]),
    ("/api/draft/insights", ["GET"]),
]


def build_draft_router(service: DraftService) -> APIRouter:
    router = APIRouter(tags=["draft"])

    @router.get("/api/teams/slots", response_model=TeamSlotListResponse)
    def list_team_slots() -> TeamSlotListResponse:
        return service.list_team_slots()

    @router.put("/api/teams/slots/{slot_number}", response_model=TeamSlotItem)
    def save_team_slot(slot_number: int, payload: TeamSlotSaveRequest) -> TeamSlotItem:
        return service.save_team_slot(slot_number, payload)

    @router.get("/api/teams", response_model=TeamPresetListResponse)
    def list_teams() -> TeamPresetListResponse:
        return service.list_teams()

    @router.post("/api/teams", response_model=TeamPreset)
    def create_team(payload: TeamPresetUpsert) -> TeamPreset:
        return service.create_team(payload)

    @router.put("/api/teams/{team_id}", response_model=TeamPreset)
    def update_team(team_id: str, payload: TeamPresetUpsert) -> TeamPreset:
        return service.update_team(team_id, payload)

    @router.delete("/api/teams/{team_id}", response_model=TeamPresetListResponse)
    def delete_team(team_id: str) -> TeamPresetListResponse:
        return service.delete_team(team_id)

    @router.get("/api/draft", response_model=TeamDraft)
    def get_draft() -> TeamDraft:
        return service.get_draft()

    @router.put("/api/draft", response_model=TeamDraft)
    def update_draft(payload: TeamDraftUpdate) -> TeamDraft:
        return service.update_draft(payload)

    @router.post("/api/draft/apply-team", response_model=TeamDraft)
    def apply_team(payload: DraftApplyTeamRequest) -> TeamDraft:
        return service.apply_team_to_draft(payload)

    @router.post("/api/draft/swap-sides", response_model=TeamDraft)
    def swap_sides() -> TeamDraft:
        return service.swap_sides()

    @router.post("/api/draft/swap", response_model=TeamDraft)
    def swap_roles(payload: DraftSwapRequest) -> TeamDraft:
        return service.swap_roles(payload)

    @router.post("/api/draft/reset", response_model=TeamDraft)
    def reset_draft(my_role: RoleType | None = Query(default=None)) -> TeamDraft:
        return service.reset_draft(my_role=my_role)

    @router.get("/api/draft/insights", response_model=DraftLocalInsights)
    def get_draft_insights() -> DraftLocalInsights:
        return service.analyze_local_insights()

    return router


def create_draft_app(
    *,
    config: AppConfig | None = None,
    store: LocalStore | None = None,
    resolver: ChampionResolver | None = None,
) -> FastAPI:
    cfg = config or load_config()
    st = store or LocalStore(db_path=cfg.db_path, ai_cache_ttl_days=cfg.ai_cache_ttl_days)
    res = resolver or DataDragonClient(cache_dir=cfg.ddragon_cache_dir).resolver
    svc = DraftService(store=st, resolver=res)

    app = FastAPI(title="LoL Counter Coach - Draft Service", version="0.3.0")
    install_error_handlers(app)
    app.include_router(build_draft_router(svc))
    return app


if __name__ == "__main__":
    import uvicorn

    cfg = load_config()
    port = int(os.environ.get("DRAFT_SERVICE_PORT", "8083"))
    uvicorn.run(create_draft_app(config=cfg), host=cfg.host, port=port)
