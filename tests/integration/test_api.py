"""FastAPI ローカルサーバーのエンドポイント統合テスト（0トークンAPI・プロフィール永続化・UI配信）。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.coach.ai_service import TokenCounts
from app.config import AppConfig
from app.data.ddragon import DataDragonClient
from app.data.store import LocalStore
from app.models import CoachAdviceStructured, MatchupGenerationPayload
from app.server import create_app


class StubAIService:
    def generate_matchup(self, opponent, *, role_hint=None, use_web_search=False):
        return (
            MatchupGenerationPayload(
                lane="Mid",
                recommended_counters=["Vex", "Malphite"],
                counter_reasons="CCで止めやすい",
                do_not_pick=["Lux"],
                do_not_pick_reasons="脆い",
                playstyle_tips="WのCDを管理",
            ),
            TokenCounts(80, 60, 140),
        )

    def generate_custom_advice(self, **kwargs):
        return (
            CoachAdviceStructured(
                headline="マルファイトで堅実に受ける",
                recommended_picks=["マルファイト"],
                avoid_picks=["アーリ"],
                lane_plan=["レベル6までタワー下で安全にファーム"],
                cooldown_punish=["相手W後にQハラス"],
                power_spikes=["レベル6でガンク合わせ"],
                macro_tips=["ドラゴン前でエンゲージ"],
            ),
            TokenCounts(120, 90, 210),
        )


def _create_test_client(tmp_path: Path, shutdown_hook=None) -> TestClient:
    cfg = AppConfig(data_dir=tmp_path / "data")
    dd = DataDragonClient(
        cache_dir=cfg.ddragon_cache_dir,
        ttl_hours=24,
        fetcher=lambda _url: (_ for _ in ()).throw(RuntimeError("offline")),
    )
    store = LocalStore(db_path=cfg.db_path)
    app = create_app(
        config=cfg,
        ddragon=dd,
        store=store,
        ai_service=StubAIService(),
        shutdown_hook=shutdown_hook,
    )
    return TestClient(app)


def test_zero_token_endpoints_and_role_profile(tmp_path: Path) -> None:
    client = _create_test_client(tmp_path)

    # ヘルスチェック & 静的UI配信
    assert client.get("/api/health").status_code == 200
    assert client.get("/").status_code == 200
    assert client.get("/styles.css").status_code == 200
    assert client.get("/api.js").status_code == 200
    assert client.get("/app.js").status_code == 200

    # チャンピオン一覧
    champs = client.get("/api/champions").json()
    assert champs["latest_patch"]
    assert len(champs["champions"]) > 10

    # 0トークン詳細＋1v1比較
    ov = client.get("/api/champions/ヤスオ?role=MID&my_champion=ヴェックス").json()
    assert ov["champion"]["id"] == "yasuo"
    assert ov["matchup"]["champion_id"] == "yasuo"
    assert ov["head_to_head"]["my_champion"]["id"] == "vex"

    # ロール別ピックプール更新（日本語入力でもID正規化される）
    updated = client.put(
        "/api/profile",
        json={
            "active_role": "TOP",
            "role_pools": {"TOP": ["マルファイト", "レネクトン"]},
        },
    ).json()
    assert updated["active_role"] == "TOP"
    assert updated["role_pools"]["TOP"] == ["malphite", "renekton"]

    # 手動マッチアップ登録（0トークン）
    saved = client.put(
        "/api/matchups/カタリナ",
        json={
            "lane": "Mid",
            "recommended_counters": ["Galio", "Pantheon"],
            "counter_reasons": "RをCCで即中断できる",
            "do_not_pick": ["Veigar"],
            "do_not_pick_reasons": "Eで檻を抜けられる",
            "playstyle_tips": "短剣の落下地点に立たない",
        },
    ).json()
    assert saved["champion_id"] == "katarina"
    assert saved["source"] == "user"

    # 再分析エンドポイント（AI 1往復）
    ref = client.post("/api/matchups/yasuo/refresh?role=MID").json()
    assert ref["used_ai"] is True
    assert ref["tokens_used"] == 140

    # UIデザイン・ヒーロー表示設定の永続化（0トークン）
    ui_saved = client.put(
        "/api/profile",
        json={
            "ui_settings": {
                "theme": "light",
                "density": "compact",
                "font_size": "lg",
                "hero_mode": "collapsed",
            }
        },
    ).json()
    assert ui_saved["ui_settings"]["theme"] == "light"
    assert ui_saved["ui_settings"]["hero_mode"] == "collapsed"
    assert client.get("/api/profile").json()["ui_settings"]["density"] == "compact"

    # トークン設定状況・キャッシュ件数・キャッシュ全クリア
    status_before = client.get("/api/settings/status").json()
    assert status_before["model"]
    assert status_before["matchup_count"] >= 7
    assert status_before["ai_cache_count"] == 0

    # AI相談でキャッシュを1件作成 → ステータス確認 → 全クリア
    coach_res = client.post(
        "/api/coach",
        json={"message": "対面ヤスオで敵JGリーシンの時の動きは？", "role": "MID"},
    ).json()
    assert coach_res["used_ai"] is True
    assert client.get("/api/settings/status").json()["ai_cache_count"] == 1

    cleared = client.delete("/api/cache").json()
    assert cleared["deleted"] == 1
    assert client.get("/api/settings/status").json()["ai_cache_count"] == 0

    # APIトークン登録・切替・解除・削除（レスポンスに生キーが露出しないことも検証）
    secret_a = "demo-secret-token-alpha-9999"
    secret_b = "demo-secret-token-beta-8888"

    add_a = client.post(
        "/api/tokens", json={"label": "キーA", "api_key": secret_a, "activate": True}
    )
    assert add_a.status_code == 200
    assert secret_a not in add_a.text
    data_a = add_a.json()
    assert data_a["active_label"] == "キーA"
    key_a_id = data_a["active_key_id"]

    add_b = client.post(
        "/api/tokens", json={"label": "キーB", "api_key": secret_b, "activate": True}
    )
    assert add_b.status_code == 200
    assert secret_b not in add_b.text
    assert add_b.json()["active_label"] == "キーB"

    # キーAへ切替
    act = client.post(f"/api/tokens/{key_a_id}/activate").json()
    assert act["active_label"] == "キーA"
    assert client.get("/api/settings/status").json()["active_token_label"] == "キーA"

    # トークン解除（AIオフ）
    off = client.post("/api/tokens/mode", json={"mode": "none"}).json()
    assert off["active_source"] == "none"
    assert client.get("/api/settings/status").json()["ai_configured"] is False

    # キーA削除
    rem = client.delete(f"/api/tokens/{key_a_id}").json()
    assert all(i["id"] != key_a_id for i in rem["items"])


def test_local_shutdown_endpoint_invokes_hook(tmp_path: Path) -> None:
    called = {"count": 0}
    client = _create_test_client(
        tmp_path, shutdown_hook=lambda: called.__setitem__("count", called["count"] + 1)
    )
    res = client.post("/api/server/shutdown")
    assert res.status_code == 200
    assert res.json()["status"] == "shutting_down"
    assert called["count"] == 1


def test_global_exception_handler_returns_unified_json(tmp_path: Path) -> None:
    """想定外例外が起きてもプレーンテキスト500にならず統一JSONで返ることを検証。"""
    cfg = AppConfig(data_dir=tmp_path / "data")
    dd = DataDragonClient(
        cache_dir=cfg.ddragon_cache_dir,
        ttl_hours=24,
        fetcher=lambda _url: (_ for _ in ()).throw(RuntimeError("offline")),
    )
    store = LocalStore(db_path=cfg.db_path)

    def _broken_summary():
        raise ConnectionError("network down")

    store.get_token_usage_summary = _broken_summary  # type: ignore[method-assign]
    app = create_app(config=cfg, ddragon=dd, store=store, ai_service=StubAIService())

    client = TestClient(app, raise_server_exceptions=False)
    resp = client.get("/api/usage")
    assert resp.status_code == 503
    body = resp.json()
    assert body["error_code"] == "network"
    assert body["error_retryable"] is True
    assert "ネットワーク" in body["detail"]
