"""Data Dragon キャッシュ・パッチ差分検知および SQLite ストアの単体テスト。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.data.ddragon import DataDragonClient, compute_patch_gap
from app.data.store import LocalStore
from app.models import MatchupRecord, UserProfileUpdate


def _make_mock_ddragon_payloads(patch: str, yasuo_hp: int, yasuo_w_cd: str) -> dict:
    return {
        f"https://ddragon.leagueoflegends.com/cdn/{patch}/data/ja_JP/champion.json": {
            "data": {
                "Yasuo": {
                    "id": "Yasuo",
                    "name": "ヤスオ",
                    "title": "許されざる者",
                    "partype": "気流",
                    "stats": {"hp": yasuo_hp, "armor": 32, "spellblock": 32, "attackdamage": 60, "attackrange": 175, "movespeed": 345},
                },
                "Ahri": {
                    "id": "Ahri",
                    "name": "アーリ",
                    "title": "九尾の狐",
                    "partype": "マナ",
                    "stats": {"hp": 590, "armor": 21, "spellblock": 30, "attackdamage": 53, "attackrange": 550, "movespeed": 330},
                },
            }
        },
        f"https://ddragon.leagueoflegends.com/cdn/{patch}/data/ja_JP/champion/Yasuo.json": {
            "data": {
                "Yasuo": {
                    "id": "Yasuo",
                    "name": "ヤスオ",
                    "title": "許されざる者",
                    "partype": "気流",
                    "stats": {"hp": yasuo_hp, "hpperlevel": 110, "armor": 32, "armorperlevel": 4.6, "spellblock": 32, "spellblockperlevel": 2.05, "attackdamage": 60, "attackdamageperlevel": 3, "attackrange": 175, "movespeed": 345},
                    "passive": {"name": "浪人道", "description": "クリティカル率増加と<br>シールド"},
                    "spells": [
                        {"name": "抜刀", "cooldownBurn": "4", "costBurn": "0", "rangeBurn": "450", "description": "前方突き"},
                        {"name": "風殺の壁", "cooldownBurn": yasuo_w_cd, "costBurn": "0", "rangeBurn": "400", "description": "飛翔物を防ぐ"},
                        {"name": "風薙ぎ", "cooldownBurn": "0.5/0.4/0.3/0.2/0.1", "costBurn": "0", "rangeBurn": "475", "description": "対象にダッシュ"},
                        {"name": "鬼哭啾々", "cooldownBurn": "70/50/30", "costBurn": "0", "rangeBurn": "1400", "description": "ノックアップ対象へ追撃"},
                    ],
                }
            }
        },
    }


def test_patch_gap_calculation() -> None:
    assert compute_patch_gap("16.19.1", "16.19.1") == 0
    assert compute_patch_gap("16.19.1", "16.21.1") == 2
    assert compute_patch_gap("15.24.1", "16.1.1") == 1
    assert compute_patch_gap(None, "16.19.1") is None


def test_ddragon_caching_and_patch_diff_detection(tmp_path: Path) -> None:
    state = {"version": "16.19.1"}
    payloads = {
        **_make_mock_ddragon_payloads("16.19.1", yasuo_hp=590, yasuo_w_cd="26/24/22/20/18"),
        **_make_mock_ddragon_payloads("16.20.1", yasuo_hp=610, yasuo_w_cd="24/22/20/18/16"),
    }
    calls: list[str] = []

    def fetcher(url: str):
        calls.append(url)
        if url.endswith("versions.json"):
            return [state["version"]]
        return payloads[url]

    client = DataDragonClient(cache_dir=tmp_path / "dd", ttl_hours=12, fetcher=fetcher)
    res1 = client.check_patch(force=True)
    assert res1.latest_patch == "16.19.1"

    detail_old = client.get_champion_detail("ヤスオ")
    assert detail_old is not None
    assert detail_old.stats.hp == 590
    assert detail_old.skills[2].key == "W"
    assert detail_old.skills[2].cooldown == "26/24/22/20/18s"

    # 2回目の詳細取得はキャッシュヒットしてHTTP呼び出しが増えないこと
    call_count_before = len(calls)
    _ = client.get_champion_detail("ヤスオ")
    assert len(calls) == call_count_before

    # 新パッチへアップデート
    state["version"] = "16.20.1"
    res2 = client.check_patch(force=True)
    assert res2.updated is True
    assert res2.latest_patch == "16.20.1"
    assert res2.previous_patch == "16.19.1"

    detail_new = client.get_champion_detail("ヤスオ")
    assert detail_new is not None
    assert detail_new.stats.hp == 610

    diffs = client.compute_patch_diff("Yasuo", from_patch="16.19.1", to_patch="16.20.1")
    fields = {d.field: (d.before, d.after) for d in diffs}
    assert fields["基礎HP"] == ("590", "610")
    assert fields["W CD"] == ("26/24/22/20/18s", "24/22/20/18/16s")


def test_sqlite_store_persistence_profile_cache_and_usage(tmp_path: Path) -> None:
    db_file = tmp_path / "coach.db"
    store = LocalStore(db_path=db_file, ai_cache_ttl_days=14)

    # 初期シードが入っていること
    yasuo = store.get_matchup("yasuo")
    assert yasuo is not None
    assert "Renekton" in yasuo.recommended_counters

    # ロール別ピックプールの更新と再起動（別インスタンス）後の永続性
    store.update_profile(
        UserProfileUpdate(
            active_role="TOP",
            role_pools={"TOP": ["ornn", "malphite"], "MID": ["vex"]},
        )
    )
    store_reloaded = LocalStore(db_path=db_file, ai_cache_ttl_days=14)
    prof = store_reloaded.get_profile()
    assert prof.active_role == "TOP"
    assert prof.role_pools["TOP"] == ["ornn", "malphite"]
    assert prof.role_pools["MID"] == ["vex"]

    # AIキャッシュのヒットとTTL失効
    store_reloaded.set_ai_cache("fresh-key", {"headline": "ok"}, patch_version="16.20.1")
    assert store_reloaded.get_ai_cache("fresh-key") == {"headline": "ok"}

    expired_ts = (datetime.now(UTC) - timedelta(days=20)).isoformat()
    store_reloaded.set_ai_cache(
        "old-key", {"headline": "stale"}, patch_version="16.18.1", created_at=expired_ts
    )
    assert store_reloaded.get_ai_cache("old-key") is None

    # 手動マッチアップ上書き
    store_reloaded.upsert_matchup(
        MatchupRecord(
            champion_id="aurora",
            champion_name="Aurora",
            lane="Mid",
            recommended_counters=["Orianna"],
            counter_reasons="射程有利",
            do_not_pick=["Garen"],
            do_not_pick_reasons="カイトされる",
            playstyle_tips="Rの壁を意識",
            source="user",
            patch_version="16.20.1",
        )
    )
    assert store_reloaded.get_matchup("aurora").source == "user"

    # トークン使用量集計
    store_reloaded.record_token_usage("custom_advice", "gemini-3-flash-preview", 120, 80, 200)
    usage = store_reloaded.get_token_usage_summary()
    assert usage.today_calls == 1
    assert usage.total_tokens == 200
    assert usage.by_purpose["custom_advice"] == 200


def test_api_key_register_switch_disable_and_delete(tmp_path: Path) -> None:
    store = LocalStore(db_path=tmp_path / "keys.db")
    env_key = "demo-env-token-1234567890"

    # 初期状態は .env キーを利用
    raw, src, label, key_id = store.resolve_active_api_key(env_key=env_key)
    assert raw == env_key
    assert src == "env"
    assert key_id is None

    # 1つ目登録してアクティブ化
    res1 = store.add_api_key(
        label="メイン用", api_key="demo-main-token-ABCDEF1111", activate=True, env_key=env_key
    )
    assert res1.active_source == "saved"
    assert res1.active_label == "メイン用"
    assert res1.active_masked == "demo••••••1111"
    id1 = res1.items[0].id

    # 2つ目登録（即アクティブ化）→ 1つ目へ切替
    res2 = store.add_api_key(
        label="サブ用", api_key="demo-sub-token-ZZZZZZ2222", activate=True, env_key=env_key
    )
    assert res2.active_label == "サブ用"
    id2 = res2.active_key_id
    assert id2 is not None and id2 != id1

    switched = store.activate_api_key(id1, env_key=env_key)
    assert switched is not None
    assert switched.active_key_id == id1
    raw_after, _, _, _ = store.resolve_active_api_key(env_key=env_key)
    assert raw_after == "demo-main-token-ABCDEF1111"

    # AIオフ（解除）モードにすると .env があっても None を返す
    disabled = store.set_api_key_mode("none", env_key=env_key)
    assert disabled.active_source == "none"
    assert store.resolve_active_api_key(env_key=env_key)[0] is None

    # 削除
    deleted = store.delete_api_key(id1, env_key=env_key)
    assert deleted is not None
    assert all(item.id != id1 for item in deleted.items)
