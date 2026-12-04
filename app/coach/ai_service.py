"""google-genai SDK 直接呼び出しによる最小トークンAIサービス（1往復・Structured Output）。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel

from app.coach.analyzer import compress_champion_context
from app.coach.prompts import CUSTOM_ADVICE_SYSTEM_PROMPT, MATCHUP_SYSTEM_PROMPT
from app.config import AppConfig
from app.data.store import LocalStore
from app.models import (
    ChampionDetail,
    CoachAdviceStructured,
    MatchupGenerationPayload,
    MatchupRecord,
)

TModel = TypeVar("TModel", bound=BaseModel)
_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)


class AIUnavailableError(RuntimeError):
    """APIキー未設定やネットワーク不可などでAI呼び出しが実行できない場合の例外。"""


@dataclass
class TokenCounts:
    prompt_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0


class GeminiCoachService:
    """最小トークンで単発Structured Outputを実行し、消費トークンをSQLiteに記録する。"""

    def __init__(self, config: AppConfig, store: LocalStore) -> None:
        self.config = config
        self.store = store
        self._client: genai.Client | None = None
        self._client_key: str | None = None

    def _get_client(self) -> genai.Client:
        api_key, _, _, _ = self.store.resolve_active_api_key(
            env_key=self.config.gemini_api_key
        )
        if not api_key:
            self._client = None
            self._client_key = None
            raise AIUnavailableError(
                "有効な Gemini APIキー が設定されていないためAI分析を実行できません。"
                "ヘッダーの「⚙️ 設定」からAPIキーを追加・切替してください（0トークン機能はそのまま利用可能です）。"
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

        try:
            response = client.models.generate_content(
                model=model_name,
                contents=user_prompt,
                config=types.GenerateContentConfig(**config_kwargs),
            )
        except Exception as first_exc:
            if not use_web_search:
                raise self._wrap_api_error(first_exc) from first_exc
            # 一部モデル/エンドポイントで Google Search + JSON Schema 併用が非対応の場合のフォールバック
            schema_hint = json.dumps(schema.model_json_schema(), ensure_ascii=False)
            fallback_prompt = (
                f"{user_prompt}\n\n以下のJSONスキーマに厳密に従う単一のJSONオブジェクトのみを出力せよ:\n{schema_hint}"
            )
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=fallback_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        temperature=0.2,
                        tools=[types.Tool(google_search=types.GoogleSearch())],
                    ),
                )
            except Exception as second_exc:
                raise self._wrap_api_error(second_exc) from second_exc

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
                raise AIUnavailableError(
                    f"AIの応答形式を解析できませんでした。もう一度お試しください（詳細: {parse_exc}）"
                ) from parse_exc
        raise AIUnavailableError(
            f"AIから有効な応答が得られませんでした（応答先頭: {raw_text[:120]}）"
        )

    @staticmethod
    def _wrap_api_error(exc: Exception) -> AIUnavailableError:
        """Gemini API 例外をユーザーが対処しやすい日本語メッセージへ変換する。"""
        msg = str(exc)
        low = msg.lower()
        if "api_key_invalid" in low or "api key not valid" in low or "401" in low:
            return AIUnavailableError(
                "Gemini APIキー が無効です。「⚙️ 設定」から正しい APIキー を追加・切替してください。"
            )
        if "429" in low or "resource_exhausted" in low or "quota" in low:
            return AIUnavailableError(
                "Gemini API の利用上限（クォータ / レート制限）に達しました。少し待つか別キーへ切り替えてください。"
            )
        if "404" in low or "not_found" in low:
            return AIUnavailableError(
                f"指定モデルが利用できませんでした（詳細: {msg[:180]}）。"
            )
        return AIUnavailableError(
            f"AI呼び出し中にエラーが発生しました（{type(exc).__name__}: {msg[:180]}）。"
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
        if opponent:
            context_lines.append(f"対面: {compress_champion_context(opponent)}")
        if my_champion:
            context_lines.append(f"自軍ピック候補: {compress_champion_context(my_champion)}")

        # 対面・自軍以外に言及されたチャンピオン（例: 敵JG・味方JG）のみ追加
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
