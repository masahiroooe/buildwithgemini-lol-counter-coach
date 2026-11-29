"""チャンピオン名正規化・抽出ロジックの単体テスト。"""

from app.data.champion_resolver import ChampionResolver


def test_resolve_japanese_variations_and_abbreviations() -> None:
    resolver = ChampionResolver()
    assert resolver.resolve("ヤスオ") == "yasuo"
    assert resolver.resolve("やすお") == "yasuo"
    assert resolver.resolve("ヤスヲ") == "yasuo"
    assert resolver.resolve("カイ＝サ") == "kaisa"
    assert resolver.resolve("ヴェル・コズ") == "velkoz"
    assert resolver.resolve("パンテ") == "pantheon"
    assert resolver.resolve("TF") == "twistedfate"
    assert resolver.resolve("GP") == "gangplank"


def test_extract_multiple_champions_in_order() -> None:
    resolver = ChampionResolver()
    found = resolver.extract_champions(
        "Midで対面ヤスオ、敵JGリーシンの時にアーリかヴェックスならどっち？"
    )
    assert found == ["yasuo", "leesin", "ahri", "vex"]


def test_short_latin_abbreviation_does_not_false_match() -> None:
    resolver = ChampionResolver()
    # "viktor" に "vi" が誤爆しないことを確認
    assert resolver.extract_champions("viktor vs ahri") == ["viktor", "ahri"]


def test_ddragon_update_registers_new_champion() -> None:
    resolver = ChampionResolver()
    resolver.update_from_ddragon(
        {
            "Aurora": {"id": "Aurora", "name": "オーロラ", "title": "狭間の魔女"},
        }
    )
    assert resolver.resolve("オーロラ") == "aurora"
    assert resolver.resolve("おーろら") == "aurora"
    assert resolver.proper_id("aurora") == "Aurora"
    assert resolver.ja_name("aurora") == "オーロラ"
