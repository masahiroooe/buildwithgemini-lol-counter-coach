"""google-genai SDK 直接呼び出しによる最小トークンAIサービス（1往復・Structured Output）。

エラー分類と自動リトライは app.errors.execute_with_retry に委譲し、
このモジュールは Gemini API 呼び出しとトークン集計の責務のみを持つ。
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel

from app.coach.analyzer import compress_champion_context
from app.coach.prompts import (
    CUSTOM_ADVICE_SYSTEM_PROMPT,
    DRAFT_STRATEGY_SYSTEM_PROMPT,
    MATCHUP_SYSTEM_PROMPT,
)
from app.config import AppConfig
from app.data.store import LocalStore
from app.errors import AIUnavailableError, AppError, execute_with_retry
from app.models import (
    ChampionDetail,
    CoachAdviceStructured,
    DraftStrategyStructured,
    MatchupGenerationPayload,
    MatchupRecord,
)

__all__ = ["AIUnavailableError", "GeminiCoachService", "TokenCounts"]

TModel = TypeVar("TModel", bound=BaseModel)
_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)


@dataclass
class TokenCounts:
    prompt_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0


class GeminiCoachService:
    """最小トークンで単発Structured Outputを実行し、消費トークンをSQLiteに記録する。"""

    def __init__(
        self,
        config: AppConfig,
        store: LocalStore,
        *,
        sleep_fn: Callable[[float], None] = time.sleep,
        max_transient_retries: int = 2,
    ) -> None:
        self.config = config
        self.store = store
        self._sleep = sleep_fn
        self._max_transient_retries = max_transient_retries
        self._client: genai.Client | None = None
        self._client_key: str | None = None

    def _get_client(self) -> genai.Client:
        api_key, _, _, _ = self.store.resolve_active_api_key(
            env_key=self.config.gemini_api_key
        )
        if not api_key:
            self._client = None
            self._client_key = None
            raise AppError(
                "有効な Gemini APIキー が設定されていないためAI分析を実行できません。"
                "「⚙️ 設定」からAPIキーを追加・切替してください（0トークン機能はそのまま利用可能です）。",
                code="no_key",
                retryable=False,
                http_status=401,
            )
        if self._client is not None and self._client_key == api_key:
            return self._client
        self._client = genai.Client(api_key=api_key)
        self._client_key = api_key
        return self._client

    @staticmethod
    def _extract_tokens(response) -> TokenCounts:
        meta = getattr(response, "usage_metadata", None)
        if not meta:
            return TokenCounts()
        prompt = int(getattr(meta, "prompt_token_count", 0) or 0)
        output = int(getattr(meta, "candidates_token_count", 0) or 0)
        total = int(getattr(meta, "total_token_count", 0) or (prompt + output))
        return TokenCounts(prompt_tokens=prompt, output_tokens=output, total_tokens=total)

    def _call_structured(
        self,
        *,
        purpose: str,
        system_prompt: str,
        user_prompt: str,
        schema: type[TModel],
        use_web_search: bool = False,
    ) -> tuple[TModel, TokenCounts]:
        client = self._get_client()
        model_name = self.config.gemini_model

        config_kwargs: dict = {
            "system_instruction": system_prompt,
            "temperature": 0.2,
            "response_mime_type": "application/json",
            "response_schema": schema,
        }
        if use_web_search:
            config_kwargs["tools"] = [types.Tool(google_search=types.GoogleSearch())]

        def _invoke(contents: str, cfg: types.GenerateContentConfig):
            return execute_with_retry(
                lambda: client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=cfg,
                ),
                max_retries=self._max_transient_retries,
                sleep_fn=self._sleep,
            )

        try:
            response = _invoke(user_prompt, types.GenerateContentConfig(**config_kwargs))
        except AppError as err:
            # Google Search + JSON Schema 併用が非対応の場合のみテキストJSON抽出へフォールバック
            if not use_web_search or err.code != "bad_request":
                raise
            schema_hint = json.dumps(schema.model_json_schema(), ensure_ascii=False)
            fallback_prompt = (
                f"{user_prompt}\n\n以下のJSONスキーマに厳密に従う単一のJSONオブジェクトのみを出力せよ:\n{schema_hint}"
            )
            response = _invoke(
                fallback_prompt,
                types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=0.2,
                    tools=[types.Tool(google_search=types.GoogleSearch())],
                ),
            )

        tokens = self._extract_tokens(response)
        self.store.record_token_usage(
            purpose=purpose,
            model=model_name,
            prompt_tokens=tokens.prompt_tokens,
            output_tokens=tokens.output_tokens,
            total_tokens=tokens.total_tokens,
        )

        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, schema):
            return parsed, tokens

        raw_text = (getattr(response, "text", None) or "").strip()
        m = _JSON_BLOCK_RE.search(raw_text)
        if m:
            try:
                return schema.model_validate_json(m.group(0)), tokens
            except Exception as parse_exc:
                raise AppError(
                    f"AIの応答形式を解析できませんでした。もう一度お試しください（詳細: {parse_exc}）",
                    code="parse_error",
                    retryable=True,
                    http_status=502,
                ) from parse_exc
        raise AppError(
            f"AIから有効な応答が得られませんでした（応答先頭: {raw_text[:120]}）",
            code="empty_response",
            retryable=True,
            http_status=502,
        )

    def generate_matchup(
        self,
        opponent: ChampionDetail,
        *,
        role_hint: str | None = None,
        use_web_search: bool = False,
    ) -> tuple[MatchupGenerationPayload, TokenCounts]:
        """未登録または再分析対象のチャンピオン対策データを1往復で生成する。"""
        lines = [
            f"対象対面: {compress_champion_context(opponent)}",
            f"想定ロールヒント: {role_hint or '主なレーン'}",
        ]
        if use_web_search:
            lines.append(
                f"Patch {opponent.patch_version} 付近の最新メタ・勝率傾向も踏まえて回答せよ。"
            )
        return self._call_structured(
            purpose="matchup_generate",
            system_prompt=MATCHUP_SYSTEM_PROMPT,
            user_prompt="\n".join(lines),
            schema=MatchupGenerationPayload,
            use_web_search=use_web_search,
        )

    def generate_custom_advice(
        self,
        *,
        question: str,
        active_role: str,
        pool_names: list[str],
        mentioned_champions: list[ChampionDetail],
        opponent: ChampionDetail | None = None,
        my_champion: ChampionDetail | None = None,
        existing_matchup: MatchupRecord | None = None,
        draft_context: str = "",
        rank_tier: str = "",
        use_web_search: bool = False,
    ) -> tuple[CoachAdviceStructured, TokenCounts]:
        """事前収集した実数値データだけを短く注入し、1往復で個別アドバイスを生成する。"""
        context_lines = [
            f"相談ロール: {active_role}",
            f"自軍ロール別持ちチャンプ: {', '.join(pool_names) if pool_names else '未設定'}",
        ]
        if rank_tier:
            context_lines.append(f"ランク帯: {rank_tier}")
        if draft_context:
            context_lines.append(draft_context)
        if opponent:
            context_lines.append(f"対面: {compress_champion_context(opponent)}")
        if my_champion:
            context_lines.append(f"自軍ピック候補: {compress_champion_context(my_champion)}")

        seen_ids = {c.id for c in (opponent, my_champion) if c}
        for champ in mentioned_champions:
            if champ.id not in seen_ids:
                context_lines.append(f"関連チャンプ: {compress_champion_context(champ)}")
                seen_ids.add(champ.id)

        if existing_matchup:
            context_lines.append(
                f"既存対策メモ(Patch {existing_matchup.patch_version}): "
                f"推奨={','.join(existing_matchup.recommended_counters)} / "
                f"NG={','.join(existing_matchup.do_not_pick)}"
            )

        context_lines.append(f"質問: {question}")
        return self._call_structured(
            purpose="custom_advice",
            system_prompt=CUSTOM_ADVICE_SYSTEM_PROMPT,
            user_prompt="\n".join(context_lines),
            schema=CoachAdviceStructured,
            use_web_search=use_web_search,
        )

    def generate_draft_strategy(
        self,
        *,
        patch_version: str,
        ally_side: str,
        ally_team_name: str,
        enemy_team_name: str,
        ally_pools_text: str,
        enemy_pools_text: str,
        ally_picks_text: str,
        enemy_picks_text: str,
        ally_bans_text: str,
        enemy_bans_text: str,
        local_summary_lines: list[str],
        use_web_search: bool = False,
    ) -> tuple[DraftStrategyStructured, TokenCounts]:
        """5v5ドラフト（Blue/Red・両チームプール・BAN状況）からBAN/Pick戦略と拡張チャンプを1往復で生成する。"""
        side_label = "Blue（先攻: B1 / B2-B3 / B4-B5）" if ally_side == "blue" else "Red（後攻: R1-R2 / R3 / R4-R5）"
        lines = [
            f"パッチ: {patch_version}",
            f"自チームサイド: {side_label}",
            f"自チーム名: {ally_team_name}",
            f"自チーム得意プール: {ally_pools_text}",
            f"自チーム現在Pick: {ally_picks_text}",
            f"自チームBAN済: {ally_bans_text}",
            f"敵チーム名: {enemy_team_name}",
            f"敵チーム得意プール: {enemy_pools_text}",
            f"敵チーム現在Pick: {enemy_picks_text}",
            f"敵チームBAN済: {enemy_bans_text}",
        ]
        if local_summary_lines:
            lines.append("事前分析メモ: " + " / ".join(local_summary_lines))
        if use_web_search:
            lines.append(f"Patch {patch_version} の最新プロ・高レートドラフト傾向も踏まえよ。")

        return self._call_structured(
            purpose="draft_strategy",
            system_prompt=DRAFT_STRATEGY_SYSTEM_PROMPT,
            user_prompt="\n".join(lines),
            schema=DraftStrategyStructured,
            use_web_search=use_web_search,
        )
