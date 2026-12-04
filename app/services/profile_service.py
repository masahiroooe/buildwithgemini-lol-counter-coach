"""ユーザープロフィール・持ちチャンプ・UI設定・APIキー・AI使用量管理サービス。"""

from __future__ import annotations

from app.config import AppConfig
from app.data.champion_resolver import ChampionResolver
from app.data.seed_matchups import DEFAULT_ROLE_OPPONENTS
from app.data.store import LocalStore
from app.errors import AppError
from app.models import (
    ApiKeyCreateRequest,
    ApiKeyListResponse,
    ApiKeyModeRequest,
    OpponentPresetRequest,
    TokenStatusResponse,
    TokenUsageSummary,
    UserProfile,
    UserProfileUpdate,
)


class ProfileService:
    """持ちチャンプ・定番対面・UI設定・APIキー・使用量を担う独立サービス。"""

    def __init__(
        self,
        *,
        config: AppConfig,
        store: LocalStore,
        resolver: ChampionResolver,
    ) -> None:
        self.config = config
        self.store = store
        self.resolver = resolver

    def get_profile(self) -> UserProfile:
        return self.store.get_profile()

    def update_profile(self, payload: UserProfileUpdate) -> UserProfile:
        clean_update = payload.model_copy(
            update={
                "role_pools": self.resolver.resolve_role_map(payload.role_pools),
                "role_opponents": self.resolver.resolve_role_map(payload.role_opponents),
            }
        )
        return self.store.update_profile(clean_update)

    def apply_opponent_presets(self, payload: OpponentPresetRequest) -> UserProfile:
        """高ピック率の定番対面を1ロールまたは全5ロールへ補充（または上書き）する。"""
        current = self.store.get_profile()
        merged = {role: list(champs) for role, champs in current.role_opponents.items()}
        target_roles = [payload.role] if payload.role else list(DEFAULT_ROLE_OPPONENTS.keys())

        for role in target_roles:
            presets = list(DEFAULT_ROLE_OPPONENTS.get(role, []))
            if payload.overwrite:
                merged[role] = presets
            else:
                existing = merged.get(role, [])
                seen = set(existing)
                for cid in presets:
                    if cid not in seen:
                        existing.append(cid)
                        seen.add(cid)
                merged[role] = existing

        return self.store.update_profile(UserProfileUpdate(role_opponents=merged))

    def get_usage(self) -> TokenUsageSummary:
        return self.store.get_token_usage_summary()

    def get_settings_status(self) -> TokenStatusResponse:
        token_info = self.store.list_api_keys(env_key=self.config.gemini_api_key)
        return TokenStatusResponse(
            ai_configured=token_info.active_source != "none",
            active_token_source=token_info.active_source,
            active_token_label=token_info.active_label,
            active_token_masked=token_info.active_masked,
            model=self.config.gemini_model,
            patch_check_ttl_hours=self.config.patch_check_ttl_hours,
            ai_cache_ttl_days=self.config.ai_cache_ttl_days,
            ai_cache_count=self.store.count_ai_cache(),
            matchup_count=self.store.count_matchups(),
            usage=self.store.get_token_usage_summary(),
        )

    def list_tokens(self) -> ApiKeyListResponse:
        return self.store.list_api_keys(env_key=self.config.gemini_api_key)

    def add_token(self, payload: ApiKeyCreateRequest) -> ApiKeyListResponse:
        try:
            return self.store.add_api_key(
                label=payload.label,
                api_key=payload.api_key,
                activate=payload.activate,
                env_key=self.config.gemini_api_key,
            )
        except ValueError as exc:
            raise AppError(str(exc), code="bad_request", retryable=False, http_status=400) from exc

    def activate_token(self, key_id: str) -> ApiKeyListResponse:
        result = self.store.activate_api_key(key_id, env_key=self.config.gemini_api_key)
        if result is None:
            raise AppError(
                "指定されたAPIキーが見つかりません。",
                code="not_found",
                retryable=False,
                http_status=404,
            )
        return result

    def set_token_mode(self, payload: ApiKeyModeRequest) -> ApiKeyListResponse:
        return self.store.set_api_key_mode(payload.mode, env_key=self.config.gemini_api_key)

    def delete_token(self, key_id: str) -> ApiKeyListResponse:
        result = self.store.delete_api_key(key_id, env_key=self.config.gemini_api_key)
        if result is None:
            raise AppError(
                "指定されたAPIキーが見つかりません。",
                code="not_found",
                retryable=False,
                http_status=404,
            )
        return result

    def purge_cache(self) -> dict[str, int]:
        return {"deleted": self.store.purge_expired_cache()}

    def clear_cache(self) -> dict[str, int]:
        return {"deleted": self.store.clear_all_ai_cache()}
