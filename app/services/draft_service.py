"""5v5 チーム編成（ドラフト）・最大10チーム登録・0トークンBAN影響分析を担う独立サービス。"""

from __future__ import annotations

from app.data.champion_resolver import ChampionResolver
from app.data.store import ROLES, LocalStore
from app.errors import AppError
from app.models import (
    MAX_BANS_PER_SIDE,
    MAX_TEAM_PRESETS,
    MAX_TEAM_ROLE_POOL,
    DraftApplyTeamRequest,
    DraftLocalInsights,
    DraftRolePrediction,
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


class DraftService:
    """10チーム管理・自軍/敵軍5枠編成・BAN10枠・0トークン即時予測を担う独立ドメインサービス。"""

    def __init__(self, *, store: LocalStore, resolver: ChampionResolver) -> None:
        self.store = store
        self.resolver = resolver

    def _resolve_side(
        self, side_map: dict[str, str | None] | None
    ) -> dict[str, str | None] | None:
        if side_map is None:
            return None
        resolved: dict[str, str | None] = {}
        for role, raw in side_map.items():
            if raw is None or not str(raw).strip():
                resolved[role] = None
            else:
                resolved[role] = self.resolver.resolve_or_lower(str(raw))
        return resolved

    def _resolve_bans(self, bans: list[str] | None) -> list[str] | None:
        if bans is None:
            return None
        seen: set[str] = set()
        resolved: list[str] = []
        for raw in bans:
            cid = self.resolver.resolve_or_lower(str(raw))
            if cid and cid not in seen:
                seen.add(cid)
                resolved.append(cid)
                if len(resolved) >= MAX_BANS_PER_SIDE:
                    break
        return resolved

    def _resolve_team_pools(self, raw: dict[str, list[str]]) -> dict[str, list[str]]:
        resolved = self.resolver.resolve_role_map(raw) or {}
        return {role: resolved.get(role, [])[:MAX_TEAM_ROLE_POOL] for role in ROLES}

    # --- 10チーム登録 CRUD ---

    def list_teams(self) -> TeamPresetListResponse:
        return TeamPresetListResponse(
            max_teams=MAX_TEAM_PRESETS,
            teams=self.store.list_team_presets(),
        )

    def create_team(self, payload: TeamPresetUpsert) -> TeamPreset:
        clean = payload.model_copy(update={"role_pools": self._resolve_team_pools(payload.role_pools)})
        try:
            return self.store.create_team_preset(clean)
        except ValueError as exc:
            raise AppError(str(exc), code="bad_request", retryable=False, http_status=400) from exc

    def update_team(self, team_id: str, payload: TeamPresetUpsert) -> TeamPreset:
        clean = payload.model_copy(update={"role_pools": self._resolve_team_pools(payload.role_pools)})
        try:
            updated = self.store.update_team_preset(team_id, clean)
        except ValueError as exc:
            raise AppError(str(exc), code="bad_request", retryable=False, http_status=400) from exc
        if updated is None:
            raise AppError(
                "指定されたチームが見つかりません。",
                code="not_found",
                retryable=False,
                http_status=404,
            )
        return updated

    def delete_team(self, team_id: str) -> TeamPresetListResponse:
        deleted = self.store.delete_team_preset(team_id)
        if not deleted:
            raise AppError(
                "指定されたチームが見つかりません。",
                code="not_found",
                retryable=False,
                http_status=404,
            )
        return self.list_teams()

    # --- 番号付きチームスロット（1〜10・チーム名不要） ---

    @staticmethod
    def _parse_slot_number(team_id: str | None) -> int | None:
        if not team_id or not team_id.startswith("slot_"):
            return None
        try:
            num = int(team_id.split("_", 1)[1])
            return num if 1 <= num <= MAX_TEAM_PRESETS else None
        except ValueError:
            return None

    def list_team_slots(self) -> TeamSlotListResponse:
        existing = {t.id: t for t in self.store.list_team_presets()}
        slots: list[TeamSlotItem] = []
        for num in range(1, MAX_TEAM_PRESETS + 1):
            tid = f"slot_{num}"
            preset = existing.get(tid)
            pools = (
                preset.role_pools
                if preset
                else {role: [] for role in ROLES}
            )
            has_data = any(bool(pools.get(r)) for r in ROLES)
            slots.append(
                TeamSlotItem(
                    slot=num,
                    team_id=tid,
                    role_pools=pools,
                    has_data=has_data,
                    updated_at=preset.updated_at if preset else "",
                )
            )
        return TeamSlotListResponse(slots=slots)

    def save_team_slot(self, slot_number: int, payload: TeamSlotSaveRequest) -> TeamSlotItem:
        if not (1 <= slot_number <= MAX_TEAM_PRESETS):
            raise AppError(
                f"チーム番号は 1〜{MAX_TEAM_PRESETS} の範囲で指定してください。",
                code="bad_request",
                retryable=False,
                http_status=400,
            )
        clean_pools = self._resolve_team_pools(payload.role_pools)
        saved = self.store.upsert_team_slot(slot_number, clean_pools)
        return TeamSlotItem(
            slot=slot_number,
            team_id=saved.id,
            role_pools=saved.role_pools,
            has_data=any(bool(saved.role_pools.get(r)) for r in ROLES),
            updated_at=saved.updated_at,
        )

    # --- 5v5 ドラフト編成 CRUD ---

    def get_draft(self) -> TeamDraft:
        return self.store.get_draft()

    def update_draft(self, payload: TeamDraftUpdate) -> TeamDraft:
        updates: dict = {}
        if payload.ally is not None:
            updates["ally"] = self._resolve_side(payload.ally)
        if payload.enemy is not None:
            updates["enemy"] = self._resolve_side(payload.enemy)
        if payload.ally_bans is not None:
            updates["ally_bans"] = self._resolve_bans(payload.ally_bans)
        if payload.enemy_bans is not None:
            updates["enemy_bans"] = self._resolve_bans(payload.enemy_bans)
        clean = payload.model_copy(update=updates) if updates else payload
        return self.store.update_draft(clean)

    def apply_team_to_draft(self, req: DraftApplyTeamRequest) -> TeamDraft:
        """登録済みチームを自軍または敵軍に紐付け、BANされていない主力ピックを各ロールへ適用する。"""
        current = self.store.get_draft()
        if not req.team_id:
            if req.side == "ally":
                return self.store.update_draft(TeamDraftUpdate(ally_team_id=None))
            return self.store.update_draft(TeamDraftUpdate(enemy_team_id=None))

        team = self.store.get_team_preset(req.team_id)
        if team is None:
            slot_num = self._parse_slot_number(req.team_id)
            if slot_num is not None:
                team = TeamPreset(
                    id=req.team_id,
                    name=f"チーム{slot_num}",
                    role_pools={role: [] for role in ROLES},
                )
            else:
                raise AppError(
                    "指定された登録チームが見つかりません。",
                    code="not_found",
                    retryable=False,
                    http_status=404,
                )

        banned = set(current.ally_bans) | set(current.enemy_bans)
        other_picks = {
            cid for cid in (current.enemy if req.side == "ally" else current.ally).values() if cid
        }
        used: set[str] = set()
        new_picks: dict[str, str | None] = {role: None for role in ROLES}

        if req.fill_picks:
            for role in ROLES:
                pool = team.role_pools.get(role, [])
                picked = None
                for cid in pool:
                    if cid not in banned and cid not in other_picks and cid not in used:
                        picked = cid
                        used.add(cid)
                        break
                new_picks[role] = picked

        if req.side == "ally":
            return self.store.update_draft(
                TeamDraftUpdate(
                    ally_team_id=team.id,
                    ally=new_picks if req.fill_picks else None,
                )
            )
        return self.store.update_draft(
            TeamDraftUpdate(
                enemy_team_id=team.id,
                enemy=new_picks if req.fill_picks else None,
            )
        )

    def swap_sides(self) -> TeamDraft:
        """自チーム⇔敵チーム（紐付けチーム・Pick・BAN・Blue/Redサイド）を一括反転する。"""
        current = self.store.get_draft()
        next_side = "red" if current.ally_side == "blue" else "blue"
        return self.store.update_draft(
            TeamDraftUpdate(
                ally_side=next_side,
                ally_team_id=current.enemy_team_id,
                enemy_team_id=current.ally_team_id,
                ally=dict(current.enemy),
                enemy=dict(current.ally),
                ally_bans=list(current.enemy_bans),
                enemy_bans=list(current.ally_bans),
            )
        )

    def swap_roles(self, req: DraftSwapRequest) -> TeamDraft:
        """指定チーム（ally / enemy / both）の2ロールのチャンピオンを入れ替える。"""
        current = self.store.get_draft()
        if req.role_a == req.role_b:
            return current

        ally = dict(current.ally)
        enemy = dict(current.enemy)
        if req.side in ("ally", "both"):
            ally[req.role_a], ally[req.role_b] = ally[req.role_b], ally[req.role_a]
        if req.side in ("enemy", "both"):
            enemy[req.role_a], enemy[req.role_b] = enemy[req.role_b], enemy[req.role_a]

        return self.store.update_draft(TeamDraftUpdate(ally=ally, enemy=enemy))

    def reset_draft(self, *, my_role: RoleType | None = None) -> TeamDraft:
        """次の試合用に自チーム・敵チームの全10枠・BAN10枠を一括クリアする。"""
        return self.store.reset_draft(my_role=my_role)

    # --- 0トークン即時分析（BAN影響・敵Pick予想・ターゲットBAN候補・奪い合い） ---

    def _get_effective_pools(
        self, draft: TeamDraft
    ) -> tuple[str, dict[str, list[str]], str, dict[str, list[str]]]:
        """自チーム・敵チームのロール別プールを解決する（未紐付け時はプロフ・現在Pickで補完）。"""
        ally_team = (
            self.store.get_team_preset(draft.ally_team_id) if draft.ally_team_id else None
        )
        enemy_team = (
            self.store.get_team_preset(draft.enemy_team_id) if draft.enemy_team_id else None
        )

        ally_slot_num = self._parse_slot_number(draft.ally_team_id)
        enemy_slot_num = self._parse_slot_number(draft.enemy_team_id)
        ally_name = (
            ally_team.name
            if ally_team
            else (f"チーム{ally_slot_num}" if ally_slot_num else "自チーム（カスタム）")
        )
        enemy_name = (
            enemy_team.name
            if enemy_team
            else (f"チーム{enemy_slot_num}" if enemy_slot_num else "敵チーム（カスタム）")
        )

        if ally_team:
            ally_pools = {r: list(ally_team.role_pools.get(r, [])) for r in ROLES}
        else:
            profile = self.store.get_profile()
            ally_pools = {r: list(profile.role_pools.get(r, []))[:MAX_TEAM_ROLE_POOL] for r in ROLES}

        enemy_pools = (
            {r: list(enemy_team.role_pools.get(r, [])) for r in ROLES}
            if enemy_team
            else {r: [] for r in ROLES}
        )

        # 現在ドラフト欄に入力されているチャンピオンも先頭候補として補完
        for r in ROLES:
            if draft.ally.get(r) and draft.ally[r] not in ally_pools[r]:
                ally_pools[r].insert(0, draft.ally[r])  # type: ignore[arg-type]
            if draft.enemy.get(r) and draft.enemy[r] not in enemy_pools[r]:
                enemy_pools[r].insert(0, draft.enemy[r])  # type: ignore[arg-type]

        return ally_name, ally_pools, enemy_name, enemy_pools

    def analyze_local_insights(self) -> DraftLocalInsights:
        """0トークンでBAN影響・敵の代替Pick予想・ターゲットBAN・奪い合いチャンプを即時算出。"""
        draft = self.store.get_draft()
        ally_name, ally_pools, enemy_name, enemy_pools = self._get_effective_pools(draft)

        banned = set(draft.ally_bans) | set(draft.enemy_bans)
        ally_locked = {cid for cid in draft.ally.values() if cid}
        enemy_locked = {cid for cid in draft.enemy.values() if cid}

        predictions: list[DraftRolePrediction] = []
        banned_enemy_mains: list[str] = []
        target_bans: list[str] = []
        enemy_ban_threats: list[str] = []

        for role in ROLES:
            pool = enemy_pools.get(role, [])
            locked = draft.enemy.get(role)
            primary = pool[0] if pool else None
            banned_in_pool = [cid for cid in pool if cid in banned]
            primary_banned = bool(primary and primary in banned)

            # 残り候補（BAN・自軍Pick済み・他レーン確定済み除外）
            other_enemy_locked = enemy_locked - ({locked} if locked else set())
            available = [
                cid
                for cid in pool
                if cid not in banned and cid not in ally_locked and cid not in other_enemy_locked
            ]
            pool_depleted = bool(pool) and not available and (not locked or locked in banned)

            if primary_banned and primary:
                banned_enemy_mains.append(f"{role}: {self.resolver.ja_name(primary)}")

            if locked and locked in banned:
                alt_text = (
                    " / ".join(self.resolver.ja_name(c) for c in available[:3])
                    if available
                    else "登録プール枯渇（オフピック強制）"
                )
                note = f"設定中の {self.resolver.ja_name(locked)} がBAN済 → 代替予想: {alt_text}"
            elif primary_banned and primary:
                if available:
                    alt_text = " / ".join(self.resolver.ja_name(c) for c in available[:3])
                    note = f"主力 {self.resolver.ja_name(primary)} をBAN済 → 代替Pick予想: {alt_text}"
                else:
                    note = f"主力 {self.resolver.ja_name(primary)} を含む登録プールが全BAN（大幅有利）"
            elif locked:
                note = f"現在選択中: {self.resolver.ja_name(locked)}"
            elif available:
                top_text = " / ".join(self.resolver.ja_name(c) for c in available[:3])
                note = f"本命予想: {top_text}"
            else:
                note = "敵チームの登録プール未入力"

            predictions.append(
                DraftRolePrediction(
                    role=role,  # type: ignore[arg-type]
                    locked_pick=locked,
                    primary_pick=primary,
                    primary_banned=primary_banned,
                    predicted_candidates=available[:3],
                    banned_from_pool=banned_in_pool,
                    pool_depleted=pool_depleted,
                    note=note,
                )
            )

            # ターゲットBAN候補：敵ロールの残りプールが1〜2体と狭い箇所を優先提案
            if available and len(available) <= 2:
                cand = available[0]
                ja = self.resolver.ja_name(cand)
                if len(available) == 1:
                    target_bans.append(f"{role} {ja}（残りプール1体・BANで完全枯渇）")
                else:
                    alt_ja = self.resolver.ja_name(available[1])
                    target_bans.append(f"{role} {ja}（BANすると {alt_ja} のみへ絞れる）")

            # 自チーム側の被BAN警戒ポイント
            ally_pool = ally_pools.get(role, [])
            ally_avail = [cid for cid in ally_pool if cid not in banned]
            if ally_avail and len(ally_avail) <= 2:
                ja = self.resolver.ja_name(ally_avail[0])
                enemy_ban_threats.append(
                    f"自軍{role} {ja}（残り持ちチャンプ{len(ally_avail)}体・ターゲットBAN警戒）"
                )

        # 両チームのプールで被っている奪い合い（コンテスト）チャンピオン
        ally_all = {c for plist in ally_pools.values() for c in plist if c not in banned}
        enemy_all = {c for plist in enemy_pools.values() for c in plist if c not in banned}
        contested = sorted(ally_all & enemy_all)

        return DraftLocalInsights(
            ally_side=draft.ally_side,
            ally_team_name=ally_name,
            enemy_team_name=enemy_name,
            enemy_pick_predictions=predictions,
            target_ban_suggestions=target_bans[:5],
            enemy_ban_threats=enemy_ban_threats[:5],
            contested_champions=contested[:8],
            banned_enemy_mains=banned_enemy_mains,
        )
