"""入力を「0トークン定型処理」と「最小トークンAI分析」へ振り分けるハイブリッドルーター。"""

from __future__ import annotations

import functools
import hashlib
import re

from app.coach.ai_service import GeminiCoachService
from app.coach.analyzer import (
    build_head_to_head,
    evaluate_freshness,
    evaluate_pool_matches,
)
from app.data.champion_resolver import normalize_key
from app.data.ddragon import DataDragonClient
from app.data.store import LocalStore
from app.errors import classify_error
from app.models import (
    ChampionDetail,
    ChampionOverviewResponse,
    CoachAdviceStructured,
    CoachRequest,
    CoachResponse,
    MatchupRecord,
    RoleType,
)


def _coach_error_boundary(method):
    """CoachRouter の公開メソッドを外側から包み、全例外を統一 CoachResponse(mode='error') へ変換する。"""

    @functools.wraps(method)
    def wrapper(self: CoachRouter, *args, **kwargs) -> CoachResponse:
        try:
            return method(self, *args, **kwargs)
        except Exception as exc:
            err = classify_error(exc)
            return CoachResponse(
                mode="error",
                patch_version=self.ddragon.latest_patch,
                summary_text=err.message,
                error_code=err.code,
                error_retryable=err.retryable,
            )

    return wrapper

# 個別状況・複合分析を示唆するキーワード（これらがあれば定型0トークンではなくAI相談へ）
_COMPLEX_QUERY_RE = re.compile(
    r"(敵|味方|jg|ジャングル|ガンク|森|ローム|集団戦|ビルド|アイテム|ルーン|構成|"
    r"どう動|立ち回り|勝てない|負ける|きつい|辛い|レベル\d|lv\d|序盤|中盤|終盤|"
    r"vs|に対して|を使って|を使う時|で勝つ|どっち|どれを出|おすすめはどれ)",
    re.IGNORECASE,
)

# 単純な対策照会パターン
_SIMPLE_LOOKUP_RE = re.compile(
    r"^(?:対)?[^\s]+?(?:の)?(?:対策|カウンター|メタ|相性|弱点|情報|ステータス|スキル|ガイド|教えて|は？|\?)*$",
    re.IGNORECASE,
)


class CoachRouter:
    """コード優先（0トークン）＋必要時のみ最小トークンAIを実行する中核クラス。"""

    def __init__(
        self,
        ddragon: DataDragonClient,
        store: LocalStore,
        ai_service: GeminiCoachService,
    ) -> None:
        self.ddragon = ddragon
        self.store = store
        self.ai_service = ai_service

    def get_champion_overview(
        self,
        query: str,
        *,
        role: RoleType | None = None,
        my_champion_query: str | None = None,
    ) -> ChampionOverviewResponse | None:
        """完全0トークンでチャンピオン詳細・スキルCD・鮮度・持ちチャンプ適合度・1v1比較を返す。"""
        opponent = self.ddragon.get_champion_detail(query)
        if not opponent:
            return None

        profile = self.store.get_profile()
        active_role: RoleType = role or profile.active_role
        pool_ids = profile.role_pools.get(active_role, [])

        matchup = self.store.get_matchup(opponent.id)
        freshness = evaluate_freshness(self.ddragon, opponent.id, matchup)
        pool_matches = evaluate_pool_matches(self.ddragon, matchup, pool_ids)

        head_to_head = None
        if my_champion_query:
            my_champ = self.ddragon.get_champion_detail(my_champion_query)
            if my_champ and my_champ.id != opponent.id:
                head_to_head = build_head_to_head(my_champ, opponent)

        return ChampionOverviewResponse(
            champion=opponent,
            matchup=matchup,
            freshness=freshness,
            active_role=active_role,
            pool_matches=pool_matches,
            head_to_head=head_to_head,
        )

    @_coach_error_boundary
    def refresh_matchup(
        self,
        champion_query: str,
        *,
        role_hint: RoleType | None = None,
        use_web_search: bool = False,
    ) -> CoachResponse:
        """指定チャンピオンの対策データを最新パッチの実数値で1往復再生成しSQLiteへ保存する。"""
        opponent = self.ddragon.get_champion_detail(champion_query)
        if not opponent:
            return CoachResponse(
                mode="error",
                summary_text=f"チャンピオン '{champion_query}' が見つかりませんでした。",
                patch_version=self.ddragon.latest_patch,
                error_code="bad_request",
                error_retryable=False,
            )

        profile = self.store.get_profile()
        active_role: RoleType = role_hint or profile.active_role

        payload, tokens = self.ai_service.generate_matchup(
            opponent, role_hint=active_role, use_web_search=use_web_search
        )

        # 推奨とNGの万一の重複をコード側でも除外
        rec_set = {normalize_key(c) for c in payload.recommended_counters}
        cleaned_avoid = [
            c for c in payload.do_not_pick if normalize_key(c) not in rec_set
        ]

        saved = self.store.upsert_matchup(
            MatchupRecord(
                champion_id=opponent.id,
                champion_name=opponent.ddragon_id,
                lane=payload.lane,
                recommended_counters=payload.recommended_counters,
                counter_reasons=payload.counter_reasons,
                do_not_pick=cleaned_avoid,
                do_not_pick_reasons=payload.do_not_pick_reasons,
                playstyle_tips=payload.playstyle_tips,
                source="ai",
                patch_version=opponent.patch_version,
            )
        )
        freshness = evaluate_freshness(self.ddragon, opponent.id, saved)
        pool_matches = evaluate_pool_matches(
            self.ddragon, saved, profile.role_pools.get(active_role, [])
        )
        return CoachResponse(
            mode="ai_matchup_generated",
            used_ai=True,
            cache_hit=False,
            used_web_search=use_web_search,
            patch_version=opponent.patch_version,
            active_role=active_role,
            opponent=opponent,
            matchup=saved,
            freshness=freshness,
            pool_matches=pool_matches,
            summary_text=(
                f"{opponent.name_ja} の対策データを Patch {opponent.patch_version} 基準で更新し、"
                "ローカルDBへ保存しました（次回以降は0トークンで参照できます）。"
            ),
            tokens_used=tokens.total_tokens,
            prompt_tokens=tokens.prompt_tokens,
            output_tokens=tokens.output_tokens,
        )

    def _is_simple_lookup(
        self,
        req: CoachRequest,
        mentioned_ids: list[str],
    ) -> bool:
        """AIを呼ばずに0トークンで完結できる定型照会かを判定する。"""
        if req.force_ai or req.force_refresh or req.use_web_search:
            return False
        if req.my_champion_id:
            # 自分ピック指定でメッセージが空なら0トークンの1v1比較、質問文があるなら個別分析
            return not req.message.strip()
        if len(mentioned_ids) != 1:
            return False
        msg = req.message.strip()
        if not msg:
            return True
        if _COMPLEX_QUERY_RE.search(msg):
            return False
        return len(msg) <= 24 or bool(_SIMPLE_LOOKUP_RE.match(msg))

    @staticmethod
    def _build_cache_key(
        *,
        patch_version: str,
        role: str,
        opponent_id: str | None,
        my_champion_id: str | None,
        pool_ids: list[str],
        draft_context: str,
        message: str,
        use_web_search: bool,
    ) -> str:
        raw = "|".join(
            [
                patch_version,
                role,
                opponent_id or "",
                my_champion_id or "",
                ",".join(sorted(pool_ids)),
                normalize_key(draft_context),
                normalize_key(message),
                "web1" if use_web_search else "web0",
            ]
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _format_draft_context(self) -> str:
        """現在保存されている5v5チーム編成を最小トークンの1行要約へ変換する。"""
        draft = self.store.get_draft()
        ally_parts = [
            f"{r}:{self.ddragon.resolver.ja_name(cid)}"
            for r, cid in draft.ally.items()
            if cid
        ]
        enemy_parts = [
            f"{r}:{self.ddragon.resolver.ja_name(cid)}"
            for r, cid in draft.enemy.items()
            if cid
        ]
        if not ally_parts and not enemy_parts and not draft.ally_bans and not draft.enemy_bans:
            return ""
        side_label = "Blue先攻" if draft.ally_side == "blue" else "Red後攻"
        bans_all = [self.ddragon.resolver.ja_name(c) for c in (*draft.ally_bans, *draft.enemy_bans)]
        ban_note = f" / BAN=[{', '.join(bans_all)}]" if bans_all else ""
        return (
            f"5v5チーム編成({side_label}/担当:{draft.my_role}) "
            f"自チーム=[{', '.join(ally_parts) or '未入力'}] / "
            f"敵チーム=[{', '.join(enemy_parts) or '未入力'}]{ban_note}"
        )

    @_coach_error_boundary
    def handle_coach_request(self, req: CoachRequest) -> CoachResponse:
        """メインのハイブリッド相談処理。定型は0トークン、個別判断のみ最小トークンAIへ。"""
        self.ddragon.check_patch(force=False)
        profile = self.store.get_profile()
        active_role: RoleType = req.role or profile.active_role
        pool_ids = profile.role_pools.get(active_role, [])

        mentioned_ids = self.ddragon.resolver.extract_champions(req.message)
        # 短い単一単語メッセージ（例: "フェイ"）は resolve() でも解決を試みる
        if not mentioned_ids and req.message.strip() and len(req.message.strip()) <= 20:
            single = self.ddragon.resolver.resolve(req.message)
            if single:
                mentioned_ids = [single]

        req_opponent_id = (
            self.ddragon.resolver.resolve(req.opponent_id) if req.opponent_id else None
        )
        my_champ_id = (
            self.ddragon.resolver.resolve(req.my_champion_id)
            if req.my_champion_id
            else None
        )

        # ユーザーがチャット本文に新しいチャンピオン名を書いた場合、左ペイン選択中より本文の入力を優先する
        switched_by_message = False
        if mentioned_ids:
            if req_opponent_id and req_opponent_id in mentioned_ids:
                opponent_id = req_opponent_id
            elif my_champ_id and len(mentioned_ids) == 1 and mentioned_ids[0] == my_champ_id:
                opponent_id = req_opponent_id
            else:
                opponent_id = mentioned_ids[0]
                if req_opponent_id and opponent_id != req_opponent_id:
                    switched_by_message = True
                    if len(mentioned_ids) == 1 and not req.force_ai:
                        my_champ_id = None
        else:
            opponent_id = req_opponent_id

        if not my_champ_id and len(mentioned_ids) >= 2 and opponent_id == mentioned_ids[0]:
            # 2体目のチャンピオンが自分の持ちチャンプなら自軍候補として自動認識
            if mentioned_ids[1] in pool_ids:
                my_champ_id = mentioned_ids[1]

        opponent: ChampionDetail | None = (
            self.ddragon.get_champion_detail(opponent_id) if opponent_id else None
        )
        my_champ: ChampionDetail | None = (
            self.ddragon.get_champion_detail(my_champ_id) if my_champ_id else None
        )
        matchup = self.store.get_matchup(opponent.id) if opponent else None
        freshness = (
            evaluate_freshness(self.ddragon, opponent.id, matchup) if opponent else None
        )
        pool_matches = (
            evaluate_pool_matches(self.ddragon, matchup, pool_ids) if opponent else []
        )
        head_to_head = (
            build_head_to_head(my_champ, opponent)
            if my_champ and opponent and my_champ.id != opponent.id
            else None
        )

        draft_context = self._format_draft_context() if req.use_draft else ""

        # ルート1: 登録済みの定型照会 → 完全0トークンで即時返却
        if (
            opponent
            and matchup
            and not draft_context
            and self._is_simple_lookup(
                req.model_copy(update={"my_champion_id": my_champ_id}) if switched_by_message else req,
                mentioned_ids or [opponent.id],
            )
        ):
            return CoachResponse(
                mode="deterministic",
                used_ai=False,
                cache_hit=False,
                patch_version=opponent.patch_version,
                active_role=active_role,
                opponent=opponent,
                my_champion=my_champ,
                matchup=matchup,
                freshness=freshness,
                pool_matches=pool_matches,
                head_to_head=head_to_head,
                summary_text=(
                    f"{opponent.name_ja} の対策データをローカルDBから0トークンで取得しました。"
                ),
            )

        # ルート2: 未登録チャンピオンの単純照会 → 初回のみAIで生成しSQLiteへ永続キャッシュ
        if (
            opponent
            and matchup is None
            and not req.force_ai
            and not my_champ_id
            and (not req.message.strip() or not _COMPLEX_QUERY_RE.search(req.message))
            and len(mentioned_ids) <= 1
        ):
            return self.refresh_matchup(
                opponent.id, role_hint=active_role, use_web_search=req.use_web_search
            )

        # ルート3: 個別状況・複合分析（キャッシュ照合 → ミス時のみ1往復AI）
        question = req.message.strip()
        if not question:
            if opponent and my_champ:
                question = (
                    f"{active_role}で自分が{my_champ.name_ja}、"
                    f"対面が{opponent.name_ja}の時の具体的な勝ち方と序盤の立ち回り"
                )
            elif opponent:
                question = f"{active_role}で対面{opponent.name_ja}への最適なピックと立ち回り"
            else:
                return CoachResponse(
                    mode="error",
                    patch_version=self.ddragon.latest_patch,
                    active_role=active_role,
                    summary_text="チャンピオンを選択するか、質問内容を入力してください。",
                )

        patch = opponent.patch_version if opponent else self.ddragon.latest_patch
        cache_key = self._build_cache_key(
            patch_version=patch,
            role=active_role,
            opponent_id=opponent.id if opponent else None,
            my_champion_id=my_champ.id if my_champ else None,
            pool_ids=pool_ids,
            draft_context=draft_context,
            message=question,
            use_web_search=req.use_web_search,
        )

        if not req.force_refresh:
            cached = self.store.get_ai_cache(cache_key)
            if cached:
                advice = CoachAdviceStructured.model_validate(cached)
                return CoachResponse(
                    mode="ai_cache",
                    used_ai=False,
                    cache_hit=True,
                    used_web_search=req.use_web_search,
                    patch_version=patch,
                    active_role=active_role,
                    opponent=opponent,
                    my_champion=my_champ,
                    matchup=matchup,
                    freshness=freshness,
                    pool_matches=pool_matches,
                    head_to_head=head_to_head,
                    advice=advice,
                    summary_text="同一パッチ・同一条件の保存履歴から0トークンで回答しました。",
                )

        mentioned_details: list[ChampionDetail] = []
        for cid in mentioned_ids[:4]:
            detail = self.ddragon.get_champion_detail(cid)
            if detail:
                mentioned_details.append(detail)

        pool_names = [self.ddragon.resolver.ja_name(cid) for cid in pool_ids]

        advice, tokens = self.ai_service.generate_custom_advice(
            question=question,
            active_role=active_role,
            pool_names=pool_names,
            mentioned_champions=mentioned_details,
            opponent=opponent,
            my_champion=my_champ,
            existing_matchup=matchup,
            draft_context=draft_context,
            rank_tier=profile.rank_tier,
            use_web_search=req.use_web_search,
        )

        self.store.set_ai_cache(cache_key, advice.model_dump(), patch_version=patch)
        return CoachResponse(
            mode="ai_custom",
            used_ai=True,
            cache_hit=False,
            used_web_search=req.use_web_search,
            patch_version=patch,
            active_role=active_role,
            opponent=opponent,
            my_champion=my_champ,
            matchup=matchup,
            freshness=freshness,
            pool_matches=pool_matches,
            head_to_head=head_to_head,
            advice=advice,
            summary_text=advice.headline,
            tokens_used=tokens.total_tokens,
            prompt_tokens=tokens.prompt_tokens,
            output_tokens=tokens.output_tokens,
        )
