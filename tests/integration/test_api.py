"""FastAPI ローカルサーバーのエンドポイント統合テスト（0トークンAPI・プロフィール永続化・UI配信）。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.coach.ai_service import TokenCounts
from app.config import AppConfig
from app.data.ddragon import DataDragonClient
from app.data.store import LocalStore
from app.models import (
    CoachAdviceStructured,
    DraftStrategyStructured,
    MatchupGenerationPayload,
    PickOrderStep,
    PoolExpansionItem,
)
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

    def generate_draft_strategy(self, **kwargs):
        return (
            DraftStrategyStructured(
                headline="Blue先攻で奪い合い枠を確保し敵MIDを絞る",
                enemy_ban_predictions=["アーリ（自軍MID主力のため警戒）"],
                enemy_pick_predictions=["MIDはヤスオBANによりヨネへピボット予想"],
                our_ban_strategy=["リー・シン（敵JGプール1体につき最優先ターゲットBAN）"],
                ban_bait_tactics=["あえてダリウスを開けて後出しカウンターを誘う"],
                pick_order_plan=[
                    PickOrderStep(
                        phase="B1",
                        role="SUP",
                        champion="ノーチラス",
                        reason="両軍奪い合い枠を先取りしてエンゲージ確保",
                    )
                ],
                pool_expansion=[
                    PoolExpansionItem(
                        role="MID",
                        champion="オリアナ",
                        reason="先出し安定かつ集団戦のAPダメージ枠を補完できる",
                    )
                ],
            ),
            TokenCounts(200, 140, 340),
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

    # ヘルスチェック & 静的UI配信（キャッシュ詰まり防止の no-store ヘッダー確認含む）
    assert client.get("/api/health").status_code == 200
    assert client.get("/").status_code == 200
    assert client.get("/styles.css").status_code == 200
    assert client.get("/api.js").status_code == 200
    app_js = client.get("/app.js")
    assert app_js.status_code == 200
    assert app_js.headers.get("cache-control") == "no-store"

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

    # 高ピック率・定番対面の補充（既存維持）＆上書きリセット（0トークン）
    client.put("/api/profile", json={"role_opponents": {"JG": ["amumu"], "TOP": ["yorick"]}})
    filled_jg = client.post(
        "/api/profile/opponents/presets",
        json={"role": "JG", "overwrite": False},
    ).json()
    assert "amumu" in filled_jg["role_opponents"]["JG"]
    assert "leesin" in filled_jg["role_opponents"]["JG"]
    assert len(filled_jg["role_opponents"]["JG"]) >= 12
    # TOP はまだ yorick のまま
    assert filled_jg["role_opponents"]["TOP"] == ["yorick"]

    # 全5ロールへ一括補充（既存 yorick を維持しつつ人気チャンプを追加）
    filled_all = client.post(
        "/api/profile/opponents/presets",
        json={"role": None, "overwrite": False},
    ).json()
    assert "yorick" in filled_all["role_opponents"]["TOP"]
    assert "aatrox" in filled_all["role_opponents"]["TOP"]
    assert len(filled_all["role_opponents"]["MID"]) >= 12
    assert len(filled_all["role_opponents"]["BOT"]) >= 12
    assert len(filled_all["role_opponents"]["SUP"]) >= 12

    # 上書きリセット（TOPを初期定番12体のみに戻す）
    reset_top = client.post(
        "/api/profile/opponents/presets",
        json={"role": "TOP", "overwrite": True},
    ).json()
    assert "yorick" not in reset_top["role_opponents"]["TOP"]
    assert len(reset_top["role_opponents"]["TOP"]) == 12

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


def test_draft_endpoints_and_static_editor_assets(tmp_path: Path) -> None:
    """5v5 チーム編成 API と別ウィンドウ編成エディタ（draft.html / draft.js）の統合テスト。"""
    client = _create_test_client(tmp_path)

    # 別ウィンドウ用静的アセットが配信されること
    assert client.get("/draft.html").status_code == 200
    assert client.get("/draft.css").status_code == 200
    assert client.get("/draft.js").status_code == 200

    # 初期取得
    d0 = client.get("/api/draft").json()
    assert d0["my_role"] == "MID"
    assert d0["ally"]["MID"] is None

    # 更新（日本語名→ID正規化）
    d1 = client.put(
        "/api/draft",
        json={
            "my_role": "TOP",
            "ally": {"TOP": "マルファイト", "MID": "アーリ"},
            "enemy": {"TOP": "ダリウス", "MID": "ヤスオ"},
        },
    ).json()
    assert d1["my_role"] == "TOP"
    assert d1["ally"]["TOP"] == "malphite"
    assert d1["enemy"]["MID"] == "yasuo"

    # ロール入替
    d2 = client.post(
        "/api/draft/swap",
        json={"side": "enemy", "role_a": "TOP", "role_b": "MID"},
    ).json()
    assert d2["enemy"]["TOP"] == "yasuo"
    assert d2["enemy"]["MID"] == "darius"

    # 全クリア
    d3 = client.post("/api/draft/reset").json()
    assert d3["my_role"] == "TOP"
    assert all(v is None for v in d3["ally"].values())
    assert all(v is None for v in d3["enemy"].values())


def test_teams_ban_insights_and_hybrid_draft_strategy_api(tmp_path: Path) -> None:
    """10チーム登録API・BAN連動0トークン予測・ハイブリッドAI BAN/Pick戦略（キャッシュ含む）の統合テスト。"""
    client = _create_test_client(tmp_path)

    # チーム登録
    t1 = client.post(
        "/api/teams",
        json={
            "name": "自チームAlpha",
            "role_pools": {"MID": ["アーリ", "ヴェックス"], "SUP": ["ノーチラス"]},
            "notes": "エンゲージ重視",
        },
    ).json()
    t2 = client.post(
        "/api/teams",
        json={
            "name": "敵チームBeta",
            "role_pools": {"JG": ["リー・シン"], "MID": ["ヤスオ", "ヨネ"], "SUP": ["ノーチラス"]},
        },
    ).json()
    assert len(client.get("/api/teams").json()["teams"]) == 2

    # 自軍・敵軍へ適用 & BAN追加
    client.post("/api/draft/apply-team", json={"side": "ally", "team_id": t1["id"], "fill_picks": True})
    client.post("/api/draft/apply-team", json={"side": "enemy", "team_id": t2["id"], "fill_picks": True})
    client.put("/api/draft", json={"ally_side": "blue", "ally_bans": ["ヤスオ"]})

    # 0トークン即時インサイト
    ins = client.get("/api/draft/insights").json()
    assert ins["ally_team_name"] == "自チームAlpha"
    assert ins["enemy_team_name"] == "敵チームBeta"
    mid_pred = next(p for p in ins["enemy_pick_predictions"] if p["role"] == "MID")
    assert mid_pred["primary_banned"] is True
    assert mid_pred["predicted_candidates"] == ["yone"]
    assert "nautilus" in ins["contested_champions"]

    # 初回 AI BAN/Pick 戦略提案（AI呼び出し）
    s1 = client.post("/api/draft/strategy", json={"force_refresh": False}).json()
    assert s1["mode"] == "ai_strategy"
    assert s1["used_ai"] is True
    assert s1["tokens_used"] == 340
    assert s1["strategy"]["pick_order_plan"][0]["phase"] == "B1"
    assert s1["strategy"]["pool_expansion"][0]["champion"] == "オリアナ"

    # 同一条件2回目はローカルキャッシュから0トークン復元
    s2 = client.post("/api/draft/strategy", json={"force_refresh": False}).json()
    assert s2["mode"] == "ai_cache"
    assert s2["used_ai"] is False
    assert s2["cache_hit"] is True

    # BANを追加するとキャッシュキーが変わり再生成される
    client.put("/api/draft", json={"ally_bans": ["ヤスオ", "リー・シン"]})
    s3 = client.post("/api/draft/strategy", json={"force_refresh": False}).json()
    assert s3["mode"] == "ai_strategy"
    assert s3["used_ai"] is True


def test_numbered_ten_team_slots_and_champion_roles(tmp_path: Path) -> None:
    """1〜10番チームスロットの取得・明示保存・空スロット適用および全チャンピオンのレーン分類を検証。"""
    client = _create_test_client(tmp_path)

    # /api/champions が全チャンピオンに roles を返すこと
    champs = client.get("/api/champions").json()["champions"]
    assert all(len(c["roles"]) >= 1 for c in champs)
    yasuo = next(c for c in champs if c["id"] == "yasuo")
    assert "MID" in yasuo["roles"]

    # 初期状態は 1〜10 スロットすべて空
    slots0 = client.get("/api/teams/slots").json()["slots"]
    assert len(slots0) == 10
    assert all(s["has_data"] is False for s in slots0)

    # 未保存の空スロット（slot_3）へ切り替えても 404 にならず正常適用されること
    applied_empty = client.post(
        "/api/draft/apply-team",
        json={"side": "ally", "team_id": "slot_3", "fill_picks": True},
    )
    assert applied_empty.status_code == 200
    assert applied_empty.json()["ally_team_id"] == "slot_3"

    # スロット3へ複数体プールを保存（チーム名不要）
    saved3 = client.put(
        "/api/teams/slots/3",
        json={"role_pools": {"TOP": ["エイトロックス", "マルファイト"], "MID": ["アーリ", "ヴェックス"]}},
    )
    assert saved3.status_code == 200
    body3 = saved3.json()
    assert body3["slot"] == 3
    assert body3["has_data"] is True
    assert body3["role_pools"]["TOP"] == ["aatrox", "malphite"]
    assert body3["role_pools"]["MID"] == ["ahri", "vex"]

    # 範囲外スロット（11）は 400 エラー
    bad = client.put("/api/teams/slots/11", json={"role_pools": {}})
    assert bad.status_code == 400

    # 保存後のスロット3を敵チームに適用すると先頭主力が入る
    applied_enemy = client.post(
        "/api/draft/apply-team",
        json={"side": "enemy", "team_id": "slot_3", "fill_picks": True},
    ).json()
    assert applied_enemy["enemy"]["TOP"] == "aatrox"
    assert applied_enemy["enemy"]["MID"] == "ahri"

    # 1ロール最大10体まで保存でき、11体目以降は10体で上限適用されること
    eleven_champs = [
        "ahri", "yasuo", "yone", "zed", "akali", "syndra",
        "orianna", "vex", "lux", "viktor", "sylas",
    ]
    saved_ten = client.put(
        "/api/teams/slots/4",
        json={"role_pools": {"MID": eleven_champs}},
    ).json()
    assert len(saved_ten["role_pools"]["MID"]) == 10
    assert saved_ten["role_pools"]["MID"][-1] == "viktor"



def test_standalone_microservices_and_gateway_http_proxy(tmp_path: Path) -> None:
    """単体起動マイクロサービスアプリと、ゲートウェイの *_SERVICE_URL プロキシ転送を検証。"""
    from app.api.catalog_api import create_catalog_app
    from app.api.draft_api import create_draft_app
    from app.api.profile_api import create_profile_app

    cfg = AppConfig(data_dir=tmp_path / "standalone")
    dd = DataDragonClient(
        cache_dir=cfg.ddragon_cache_dir,
        ttl_hours=24,
        fetcher=lambda _url: (_ for _ in ()).throw(RuntimeError("offline")),
    )
    store = LocalStore(db_path=cfg.db_path)

    # 1) 各サービスが独立FastAPIアプリとして単体動作すること
    draft_client = TestClient(create_draft_app(config=cfg, store=store, resolver=dd.resolver))
    catalog_client = TestClient(create_catalog_app(config=cfg, ddragon=dd, store=store))
    profile_client = TestClient(create_profile_app(config=cfg, store=store, resolver=dd.resolver))

    assert catalog_client.get("/api/champions").status_code == 200
    assert profile_client.get("/api/profile").status_code == 200
    put_res = draft_client.put("/api/draft", json={"ally": {"MID": "ヴェックス"}})
    assert put_res.status_code == 200
    assert put_res.json()["ally"]["MID"] == "vex"

    # 2) ゲートウェイが DRAFT_SERVICE_URL 設定時に外部サービスへ HTTP プロキシ転送すること
    forwarded_calls: list[tuple[str, str]] = []

    def _in_memory_forwarder(
        method: str, target_url: str, body: bytes, headers: dict[str, str]
    ) -> tuple[int, bytes, str]:
        forwarded_calls.append((method, target_url))
        # http://draft.local:8083/api/draft... のパス部を単体 draft_client へ配送
        path_and_query = target_url.split("http://draft.local:8083", 1)[1]
        resp = draft_client.request(method, path_and_query, content=body, headers=headers)
        return resp.status_code, resp.content, resp.headers.get("content-type", "application/json")

    gw_cfg = AppConfig(
        data_dir=tmp_path / "gw",
        draft_service_url="http://draft.local:8083",
    )
    gw_store = LocalStore(db_path=gw_cfg.db_path)
    gw_app = create_app(
        config=gw_cfg,
        ddragon=dd,
        store=gw_store,
        ai_service=StubAIService(),
        proxy_forwarder=_in_memory_forwarder,
    )
    gw_client = TestClient(gw_app)

    # ゲートウェイ経由で GET /api/draft を叩くと独立 draft サービスのデータ（vex）が返る
    gw_draft = gw_client.get("/api/draft")
    assert gw_draft.status_code == 200
    assert gw_draft.json()["ally"]["MID"] == "vex"
    assert forwarded_calls == [("GET", "http://draft.local:8083/api/draft")]

    # POST /api/draft/reset もプロキシ転送される
    gw_reset = gw_client.post("/api/draft/reset?my_role=SUP")
    assert gw_reset.status_code == 200
    assert gw_reset.json()["my_role"] == "SUP"
    assert gw_reset.json()["ally"]["MID"] is None
    assert forwarded_calls[-1] == ("POST", "http://draft.local:8083/api/draft/reset?my_role=SUP")

