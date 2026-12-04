"""5v5 チーム編成サービス（DraftService）と AI 文脈注入の単体テスト。"""

from __future__ import annotations

from pathlib import Path

from app.coach.ai_service import TokenCounts
from app.coach.router import CoachRouter
from app.data.ddragon import DataDragonClient
from app.data.store import LocalStore
from app.models import (
    CoachAdviceStructured,
    CoachRequest,
    DraftSwapRequest,
    MatchupGenerationPayload,
    TeamDraftUpdate,
)
from app.services.draft_service import DraftService


class CapturingAIService:
    def __init__(self) -> None:
        self.custom_calls: list[dict] = []

    def generate_matchup(self, opponent, *, role_hint=None, use_web_search=False):
        return (
            MatchupGenerationPayload(
                lane="Mid",
                recommended_counters=["Vex"],
                counter_reasons="CCで止めやすい",
                do_not_pick=["Lux"],
                do_not_pick_reasons="脆い",
                playstyle_tips="WのCDを管理",
            ),
            TokenCounts(80, 60, 140),
        )

    def generate_custom_advice(self, **kwargs):
        self.custom_calls.append(kwargs)
        return (
            CoachAdviceStructured(
                headline="5v5編成を踏まえた集団戦プラン",
                recommended_picks=["ヴェックス"],
                avoid_picks=["ラックス"],
                lane_plan=["サイドの有利を活かしてドラゴン前に合流"],
                cooldown_punish=["相手MIDのブリンク後を狙う"],
                power_spikes=["レベル6でJGと連動"],
                macro_tips=["敵のエンゲージ手段を意識した立ち位置"],
            ),
            TokenCounts(150, 100, 250),
        )


def _offline_ddragon(tmp_path: Path) -> DataDragonClient:
    return DataDragonClient(
        cache_dir=tmp_path / "dd",
        ttl_hours=24,
        fetcher=lambda _url: (_ for _ in ()).throw(RuntimeError("offline")),
    )


def test_draft_service_crud_swap_reset_and_persistence(tmp_path: Path) -> None:
    db_path = tmp_path / "draft.db"
    dd = _offline_ddragon(tmp_path)
    store = LocalStore(db_path=db_path)
    svc = DraftService(store=store, resolver=dd.resolver)

    # 初期状態は5枠すべて空
    initial = svc.get_draft()
    assert initial.my_role == "MID"
    assert all(v is None for v in initial.ally.values())
    assert all(v is None for v in initial.enemy.values())

    # 日本語名を含めて更新 → 英語IDへ正規化 & DB永続化
    updated = svc.update_draft(
        TeamDraftUpdate(
            my_role="MID",
            ally={"TOP": "マルファイト", "JG": "リー・シン", "MID": "ヴェックス"},
            enemy={"TOP": "ダリウス", "MID": "ヤスオ", "SUP": "スレッシュ"},
        )
    )
    assert updated.ally["TOP"] == "malphite"
    assert updated.ally["MID"] == "vex"
    assert updated.enemy["MID"] == "yasuo"
    assert updated.enemy["SUP"] == "thresh"

    # 別インスタンスから読み直しても永続化されていること
    reloaded = DraftService(store=LocalStore(db_path=db_path), resolver=dd.resolver).get_draft()
    assert reloaded.ally["TOP"] == "malphite"
    assert reloaded.enemy["MID"] == "yasuo"

    # ロール入替（enemy側 TOP <-> MID）
    swapped_enemy = svc.swap_roles(DraftSwapRequest(side="enemy", role_a="TOP", role_b="MID"))
    assert swapped_enemy.enemy["TOP"] == "yasuo"
    assert swapped_enemy.enemy["MID"] == "darius"
    assert swapped_enemy.ally["TOP"] == "malphite"  # ally側は変わらない

    # ロール入替（both側 TOP <-> MID）
    swapped_both = svc.swap_roles(DraftSwapRequest(side="both", role_a="TOP", role_b="MID"))
    assert swapped_both.ally["TOP"] == "vex"
    assert swapped_both.ally["MID"] == "malphite"
    assert swapped_both.enemy["TOP"] == "darius"
    assert swapped_both.enemy["MID"] == "yasuo"

    # ワンクリック全クリア（my_role 維持）
    cleared = svc.reset_draft()
    assert cleared.my_role == "MID"
    assert all(v is None for v in cleared.ally.values())
    assert all(v is None for v in cleared.enemy.values())


def test_coach_router_injects_5v5_draft_context_and_cache_key(tmp_path: Path) -> None:
    dd = _offline_ddragon(tmp_path)
    store = LocalStore(db_path=tmp_path / "coach.db")
    draft_svc = DraftService(store=store, resolver=dd.resolver)
    ai = CapturingAIService()
    router = CoachRouter(ddragon=dd, store=store, ai_service=ai)

    draft_svc.update_draft(
        TeamDraftUpdate(
            my_role="MID",
            ally={"TOP": "マルファイト", "MID": "ヴェックス"},
            enemy={"TOP": "ダリウス", "MID": "ヤスオ"},
        )
    )

    # use_draft=True で AI 相談 → 5v5編成要約文字列が draft_context として渡される
    res1 = router.handle_coach_request(
        CoachRequest(
            message="この5v5構成で集団戦の立ち回りを教えて",
            role="MID",
            opponent_id="yasuo",
            my_champion_id="vex",
            use_draft=True,
            force_ai=True,
        )
    )
    assert res1.used_ai is True
    assert len(ai.custom_calls) == 1
    ctx1 = ai.custom_calls[0]["draft_context"]
    assert "TOP:マルファイト" in ctx1
    assert "MID:ヤスオ" in ctx1

    # 同じ編成＆同じ質問なら 0 トークンキャッシュヒット
    res2 = router.handle_coach_request(
        CoachRequest(
            message="この5v5構成で集団戦の立ち回りを教えて",
            role="MID",
            opponent_id="yasuo",
            my_champion_id="vex",
            use_draft=True,
            force_ai=True,
        )
    )
    assert res2.used_ai is False
    assert res2.mode == "ai_cache"
    assert len(ai.custom_calls) == 1

    # 敵構成が変わるとキャッシュキーが変わり、新しい5v5編成で再生成される
    draft_svc.update_draft(TeamDraftUpdate(enemy={"TOP": "レネクトン", "MID": "ヤスオ"}))
    res3 = router.handle_coach_request(
        CoachRequest(
            message="この5v5構成で集団戦の立ち回りを教えて",
            role="MID",
            opponent_id="yasuo",
            my_champion_id="vex",
            use_draft=True,
            force_ai=True,
        )
    )
    assert res3.used_ai is True
    assert len(ai.custom_calls) == 2
    assert "TOP:レネクトン" in ai.custom_calls[1]["draft_context"]


def test_ten_team_presets_apply_ban_predictions_and_swap_sides(tmp_path: Path) -> None:
    """最大10チーム登録上限・BAN連動の敵Pick予想・陣営反転の単体テスト。"""
    import pytest

    from app.errors import AppError
    from app.models import DraftApplyTeamRequest, TeamPresetUpsert

    dd = _offline_ddragon(tmp_path)
    store = LocalStore(db_path=tmp_path / "teams.db")
    svc = DraftService(store=store, resolver=dd.resolver)

    # 10チームまで登録可能
    team_a = svc.create_team(
        TeamPresetUpsert(
            name="自チームA",
            role_pools={
                "TOP": ["マルファイト", "オーン"],
                "JG": ["リー・シン", "ヴィエゴ"],
                "MID": ["アーリ", "ヴェックス"],
                "BOT": ["ジンクス"],
                "SUP": ["スレッシュ", "ノーチラス"],
            },
            notes="集団戦構成",
        )
    )
    team_b = svc.create_team(
        TeamPresetUpsert(
            name="敵チームB",
            role_pools={
                "TOP": ["ダリウス", "セト"],
                "JG": ["リー・シン"],
                "MID": ["ヤスオ", "ヨネ"],
                "BOT": ["カイサ", "エズリアル"],
                "SUP": ["ノーチラス", "レオナ"],
            },
            notes="序盤JG主導",
        )
    )
    for i in range(3, 11):
        svc.create_team(TeamPresetUpsert(name=f"チーム{i}"))
    assert len(svc.list_teams().teams) == 10

    # 11チーム目は400エラーで拒否されること
    with pytest.raises(AppError) as exc_info:
        svc.create_team(TeamPresetUpsert(name="11チーム目"))
    assert exc_info.value.http_status == 400

    # 自軍にチームA、敵軍にチームBをセット
    svc.apply_team_to_draft(DraftApplyTeamRequest(side="ally", team_id=team_a.id, fill_picks=True))
    d = svc.apply_team_to_draft(
        DraftApplyTeamRequest(side="enemy", team_id=team_b.id, fill_picks=True)
    )
    assert d.ally["MID"] == "ahri"
    assert d.enemy["MID"] == "yasuo"
    assert d.ally_side == "blue"

    # ヤスオとリー・シンを自軍BANに入れる → 敵MIDはヨネへ代替予想、敵JGはプール枯渇！
    svc.update_draft(TeamDraftUpdate(ally_bans=["ヤスオ", "リー・シン"]))
    insights = svc.analyze_local_insights()
    pred_by_role = {p.role: p for p in insights.enemy_pick_predictions}
    assert pred_by_role["MID"].primary_banned is True
    assert pred_by_role["MID"].predicted_candidates == ["yone"]
    assert pred_by_role["JG"].primary_banned is True
    assert pred_by_role["JG"].pool_depleted is True
    # ノーチラスは両チーム共通の奪い合い候補（BANされていない）
    assert "nautilus" in insights.contested_champions

    # 陣営反転（自軍⇔敵軍・Blue⇔Red・BANも反転）
    flipped = svc.swap_sides()
    assert flipped.ally_side == "red"
    assert flipped.ally_team_id == team_b.id
    assert flipped.enemy_team_id == team_a.id
    assert flipped.enemy_bans == ["yasuo", "leesin"]
    assert flipped.ally_bans == []

    # チーム削除するとドラフトの紐付けIDも安全に解除される
    svc.delete_team(team_b.id)
    assert svc.get_draft().ally_team_id is None

