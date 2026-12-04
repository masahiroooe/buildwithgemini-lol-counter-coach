"""CoachRouter（0トークン優先振り分け・持ちチャンプ相性・キャッシュ・AI最小呼び出し）のテスト。"""

from __future__ import annotations

from pathlib import Path

from app.coach.ai_service import TokenCounts
from app.coach.analyzer import evaluate_freshness
from app.coach.router import CoachRouter
from app.data.ddragon import DataDragonClient
from app.data.store import LocalStore
from app.models import (
    CoachAdviceStructured,
    CoachRequest,
    MatchupGenerationPayload,
    UserProfileUpdate,
)


class FakeAIService:
    """テスト用のモックAIサービス。呼び出し回数を検証する。"""

    def __init__(self) -> None:
        self.matchup_calls = 0
        self.advice_calls = 0

    def generate_matchup(self, opponent, *, role_hint=None, use_web_search=False):
        self.matchup_calls += 1
        return (
            MatchupGenerationPayload(
                lane=role_hint or "Mid",
                recommended_counters=["Orianna", "Syndra"],
                counter_reasons="長射程で安全にハラス可能。",
                do_not_pick=["Yasuo", "Orianna"],  # 意図的に重複を入れて除外ロジックも検証
                do_not_pick_reasons="接近を止められる。",
                playstyle_tips="序盤のCDの隙を突く。",
            ),
            TokenCounts(prompt_tokens=100, output_tokens=90, total_tokens=190),
        )

    def generate_custom_advice(self, **kwargs):
        self.advice_calls += 1
        return (
            CoachAdviceStructured(
                headline="ヴェックス先出しでヤスオのEを封じる",
                recommended_picks=["ヴェックス", "マルファイト"],
                avoid_picks=["アーリ"],
                lane_plan=["レベル1〜2はミニオンを押しすぎずタワー前でフリーズ"],
                cooldown_punish=["W風の壁(26s)使用後にジャングルを呼ぶ"],
                power_spikes=["レベル6のR連携に警戒"],
                macro_tips=["サイドレーンは視界確保後に押す"],
            ),
            TokenCounts(prompt_tokens=150, output_tokens=110, total_tokens=260),
        )


def _offline_ddragon(tmp_path: Path) -> DataDragonClient:
    def failing_fetcher(_url: str):
        raise RuntimeError("offline")

    return DataDragonClient(cache_dir=tmp_path / "dd", ttl_hours=24, fetcher=failing_fetcher)


def test_registered_simple_query_uses_zero_tokens(tmp_path: Path) -> None:
    dd = _offline_ddragon(tmp_path)
    store = LocalStore(db_path=tmp_path / "coach.db")
    ai = FakeAIService()
    router = CoachRouter(ddragon=dd, store=store, ai_service=ai)

    res = router.handle_coach_request(CoachRequest(message="ヤスオの対策教えて"))
    assert res.mode == "deterministic"
    assert res.used_ai is False
    assert res.tokens_used == 0
    assert ai.matchup_calls == 0
    assert ai.advice_calls == 0
    assert res.opponent is not None and res.opponent.id == "yasuo"

    # デフォルトMIDプール ["ahri", "vex", "malphite"] の相性判定を確認
    verdicts = {p.champion_id: p.verdict for p in res.pool_matches}
    assert verdicts["vex"] == "good"
    assert verdicts["malphite"] == "good"
    assert verdicts["ahri"] == "bad"


def test_unregistered_champion_generates_once_then_zero_tokens(tmp_path: Path) -> None:
    dd = _offline_ddragon(tmp_path)
    store = LocalStore(db_path=tmp_path / "coach.db")
    ai = FakeAIService()
    router = CoachRouter(ddragon=dd, store=store, ai_service=ai)

    # 1回目: シンドラは初期未登録なのでAIが1回だけ呼ばれDB保存される
    first = router.handle_coach_request(CoachRequest(message="シンドラの対策"))
    assert first.mode == "ai_matchup_generated"
    assert first.used_ai is True
    assert ai.matchup_calls == 1
    # 推奨とNGの重複（Orianna）が除外されていること
    assert "Orianna" in first.matchup.recommended_counters
    assert "Orianna" not in first.matchup.do_not_pick

    # 2回目: SQLiteから0トークンで返却
    second = router.handle_coach_request(CoachRequest(message="シンドラの対策"))
    assert second.mode == "deterministic"
    assert second.used_ai is False
    assert ai.matchup_calls == 1


def test_complex_query_caches_and_invalidates_on_pool_change(tmp_path: Path) -> None:
    dd = _offline_ddragon(tmp_path)
    store = LocalStore(db_path=tmp_path / "coach.db")
    ai = FakeAIService()
    router = CoachRouter(ddragon=dd, store=store, ai_service=ai)

    req = CoachRequest(
        message="対面ヤスオで敵JGリーシンの時の序盤ウェーブ管理と持ちチャンプ選出は？",
        role="MID",
    )
    first = router.handle_coach_request(req)
    assert first.mode == "ai_custom"
    assert first.used_ai is True
    assert ai.advice_calls == 1

    # 同じ条件の2回目はキャッシュヒット（0トークン）
    second = router.handle_coach_request(req)
    assert second.mode == "ai_cache"
    assert second.used_ai is False
    assert second.cache_hit is True
    assert ai.advice_calls == 1

    # force_refresh=True ならキャッシュ無視で再分析
    refreshed = router.handle_coach_request(req.model_copy(update={"force_refresh": True}))
    assert refreshed.mode == "ai_custom"
    assert refreshed.used_ai is True
    assert ai.advice_calls == 2

    # 自分のMIDピックプールを変更すると別キャッシュキーになり再分析される
    store.update_profile(UserProfileUpdate(role_pools={"MID": ["renekton", "vex"]}))
    after_pool_change = router.handle_coach_request(req)
    assert after_pool_change.mode == "ai_custom"
    assert after_pool_change.used_ai is True
    assert ai.advice_calls == 3


def test_freshness_detects_missing_and_stale(tmp_path: Path) -> None:
    dd = _offline_ddragon(tmp_path)
    store = LocalStore(db_path=tmp_path / "coach.db")

    missing = evaluate_freshness(dd, "syndra", None)
    assert missing.status == "missing"

    # パッチを進めた状態をシミュレート
    dd._meta["latest_patch"] = "16.21.1"
    yasuo = store.get_matchup("yasuo")
    seed_info = evaluate_freshness(dd, "yasuo", yasuo)
    assert seed_info.status == "seed"
    assert seed_info.patch_gap == 2


def test_chat_message_champion_overrides_selected_opponent(tmp_path: Path) -> None:
    """左ペインでヤスオ選択中でも、チャットに「フェイ」と打ったらフェイ(hwei)を優先する。"""
    dd = _offline_ddragon(tmp_path)
    store = LocalStore(db_path=tmp_path / "coach.db")
    ai = FakeAIService()
    router = CoachRouter(ddragon=dd, store=store, ai_service=ai)

    res = router.handle_coach_request(
        CoachRequest(message="フェイ", opponent_id="yasuo", role="MID")
    )
    assert res.opponent is not None
    assert res.opponent.id == "hwei"
    assert res.mode == "ai_matchup_generated"
    assert ai.matchup_calls == 1


def test_ai_exception_returns_error_response_cleanly(tmp_path: Path) -> None:
    """AI呼び出しが例外を投げても500クラッシュせずmode='error'で返る。"""

    class BrokenAIService:
        def generate_matchup(self, opponent, *, role_hint=None, use_web_search=False):
            raise RuntimeError("401 API_KEY_INVALID")

        def generate_custom_advice(self, **kwargs):
            raise RuntimeError("429 RESOURCE_EXHAUSTED")

    dd = _offline_ddragon(tmp_path)
    store = LocalStore(db_path=tmp_path / "coach.db")
    router = CoachRouter(ddragon=dd, store=store, ai_service=BrokenAIService())

    res1 = router.handle_coach_request(CoachRequest(message="フェイ"))
    assert res1.mode == "error"
    assert "401" in res1.summary_text

    res2 = router.handle_coach_request(
        CoachRequest(message="敵JGリーシンの時の立ち回り", opponent_id="yasuo")
    )
    assert res2.mode == "error"
    assert "429" in res2.summary_text
