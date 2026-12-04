"""対策データ照会・手動更新・1v1比較・ハイブリッドAI相談を担う独立サービス。"""

from __future__ import annotations

import hashlib

from app.coach.router import CoachRouter
from app.data.ddragon import DataDragonClient
from app.data.store import ROLES, LocalStore
from app.errors import AppError, classify_error
from app.models import (
    ChampionOverviewResponse,
    CoachRequest,
    CoachResponse,
    DraftStrategyRequest,
    DraftStrategyResponse,
    DraftStrategyStructured,
    MatchupRecord,
    MatchupUpsertRequest,
    RoleType,
)
from app.services.draft_service import DraftService


class CoachService:
    """チャンピオン対策・再分析・ハイブリッド相談を担う独立サービス。"""

    def __init__(
        self,
        *,
        ddragon: DataDragonClient,
        store: LocalStore,
        router: CoachRouter,
    ) -> None:
        self.ddragon = ddragon
        self.store = store
        self.router = router

    def get_champion_overview(
        self,
        query: str,
        *,
        role: RoleType | None = None,
        my_champion: str | None = None,
    ) -> ChampionOverviewResponse:
        overview = self.router.get_champion_overview(
            query, role=role, my_champion_query=my_champion
        )
        if overview is None:
            raise AppError(
                f"チャンピオン '{query}' が見つかりませんでした。",
                code="not_found",
                retryable=False,
                http_status=404,
            )
        return overview

    def upsert_matchup(
        self, champion_id: str, payload: MatchupUpsertRequest
    ) -> MatchupRecord:
        resolved = self.ddragon.resolver.resolve_or_lower(champion_id)
        proper = self.ddragon.resolver.proper_id(resolved)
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
            patch_version=self.ddragon.latest_patch,
        )
        return self.store.upsert_matchup(record)

    def refresh_matchup(
        self,
        champion_id: str,
        *,
        role: RoleType | None = None,
        use_web_search: bool = False,
    ) -> CoachResponse:
        return self.router.refresh_matchup(
            champion_id, role_hint=role, use_web_search=use_web_search
        )

    def coach(self, req: CoachRequest) -> CoachResponse:
        return self.router.handle_coach_request(req)

    def suggest_draft_strategy(self, req: DraftStrategyRequest) -> DraftStrategyResponse:
        """0トークン分析＋キャッシュ付きGemini AIでBAN/Pick戦略・敵Pick予想・拡張チャンプを提案する。"""
        self.ddragon.check_patch(force=False)
        patch = self.ddragon.latest_patch
        resolver = self.ddragon.resolver
        draft_svc = DraftService(store=self.store, resolver=resolver)

        draft = draft_svc.get_draft()
        ally_name, ally_pools, enemy_name, enemy_pools = draft_svc._get_effective_pools(draft)
        insights = draft_svc.analyze_local_insights()

        def _fmt_pools(pools: dict[str, list[str]]) -> str:
            parts = [
                f"{r}:[{','.join(resolver.ja_name(c) for c in pools.get(r, [])) or '未登録'}]"
                for r in ROLES
            ]
            return " ".join(parts)

        def _fmt_picks(picks: dict[str, str | None]) -> str:
            parts = [f"{r}:{resolver.ja_name(picks[r])}" for r in ROLES if picks.get(r)]
            return ", ".join(parts) if parts else "未確定"

        def _fmt_bans(bans: list[str]) -> str:
            return ", ".join(resolver.ja_name(c) for c in bans) if bans else "なし"

        raw_key = "|".join(
            [
                "draft_strategy_v1",
                patch,
                draft.ally_side,
                ally_name,
                enemy_name,
                ",".join(f"{r}:{','.join(ally_pools.get(r, []))}" for r in ROLES),
                ",".join(f"{r}:{','.join(enemy_pools.get(r, []))}" for r in ROLES),
                ",".join(f"{r}:{draft.ally.get(r) or ''}" for r in ROLES),
                ",".join(f"{r}:{draft.enemy.get(r) or ''}" for r in ROLES),
                ",".join(sorted(draft.ally_bans)),
                ",".join(sorted(draft.enemy_bans)),
                "web1" if req.use_web_search else "web0",
            ]
        )
        cache_key = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()

        if not req.force_refresh:
            cached = self.store.get_ai_cache(cache_key)
            if cached:
                strategy = DraftStrategyStructured.model_validate(cached)
                return DraftStrategyResponse(
                    mode="ai_cache",
                    used_ai=False,
                    cache_hit=True,
                    used_web_search=req.use_web_search,
                    patch_version=patch,
                    ally_side=draft.ally_side,
                    local_insights=insights,
                    strategy=strategy,
                    summary_text="同一編成・BAN条件の戦略をローカルキャッシュから0トークンで復元しました。",
                )

        local_notes: list[str] = []
        if insights.banned_enemy_mains:
            local_notes.append(f"BAN済の敵主力={','.join(insights.banned_enemy_mains)}")
        if insights.contested_champions:
            ja_contested = [resolver.ja_name(c) for c in insights.contested_champions]
            local_notes.append(f"両軍奪い合い={','.join(ja_contested)}")
        if insights.target_ban_suggestions:
            local_notes.append(f"狭い敵枠={'; '.join(insights.target_ban_suggestions[:3])}")

        try:
            strategy, tokens = self.router.ai_service.generate_draft_strategy(
                patch_version=patch,
                ally_side=draft.ally_side,
                ally_team_name=ally_name,
                enemy_team_name=enemy_name,
                ally_pools_text=_fmt_pools(ally_pools),
                enemy_pools_text=_fmt_pools(enemy_pools),
                ally_picks_text=_fmt_picks(draft.ally),
                enemy_picks_text=_fmt_picks(draft.enemy),
                ally_bans_text=_fmt_bans(draft.ally_bans),
                enemy_bans_text=_fmt_bans(draft.enemy_bans),
                local_summary_lines=local_notes,
                use_web_search=req.use_web_search,
            )
        except Exception as exc:
            err = classify_error(exc)
            return DraftStrategyResponse(
                mode="error",
                used_ai=False,
                patch_version=patch,
                ally_side=draft.ally_side,
                local_insights=insights,
                strategy=None,
                summary_text=str(err),
                error_code=err.code,
                error_retryable=err.retryable,
            )

        self.store.set_ai_cache(cache_key, strategy.model_dump(), patch_version=patch)
        return DraftStrategyResponse(
            mode="ai_strategy",
            used_ai=True,
            cache_hit=False,
            used_web_search=req.use_web_search,
            patch_version=patch,
            ally_side=draft.ally_side,
            local_insights=insights,
            strategy=strategy,
            summary_text=strategy.headline,
            tokens_used=tokens.total_tokens,
            prompt_tokens=tokens.prompt_tokens,
            output_tokens=tokens.output_tokens,
        )
