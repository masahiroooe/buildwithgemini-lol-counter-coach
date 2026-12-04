"""初期シード用のマッチアップデータおよびロール別デフォルト設定。"""

from __future__ import annotations

from app.config import DEFAULT_FALLBACK_PATCH

# 初期登録される定番マッチアップ（DBが空の場合のみ投入される）
SEED_MATCHUPS: list[dict] = [
    {
        "champion_id": "yasuo",
        "champion_name": "Yasuo",
        "lane": "Mid",
        "recommended_counters": ["Renekton", "Vex", "Malphite", "Pantheon"],
        "counter_reasons": (
            "対象指定CCと高いバーストでヤスオの機動力を封じられる。"
            "レネクトンやパンテオンはW（風の壁）を無視して即座にスタンを入れられる。"
        ),
        "do_not_pick": ["Lux", "Velkoz", "Ahri"],
        "do_not_pick_reasons": (
            "スキルショット主体のメイジは風の壁で主力スキルを消され、"
            "ミニオンウェーブ経由のEで一気に間合いを詰められやすい。"
        ),
        "playstyle_tips": (
            "序盤W（風の壁）のCDは26秒と長い。通常攻撃でパッシブシールドを剥がしてから仕掛け、"
            "自軍ミニオンが多い場所での長期戦は避けてタワー前にフリーズする。"
        ),
        "source": "seed",
        "patch_version": DEFAULT_FALLBACK_PATCH,
    },
    {
        "champion_id": "zed",
        "champion_name": "Zed",
        "lane": "Mid",
        "recommended_counters": ["Lissandra", "Malphite", "Garen", "Pantheon"],
        "counter_reasons": (
            "リサンドラRは死の刻印（R）を完全無効化でき、高い物理防御や即時CCを持つ"
            "チャンピオンはレベル6のオールインを安全に受け流せる。"
        ),
        "do_not_pick": ["Veigar", "Xerath", "Lux"],
        "do_not_pick_reasons": (
            "移動スキルのない脆いメイジはレベル6以降のW→Rコンボを回避できず、"
            "サイドレーンでも常にキルプレッシャーを受け続ける。"
        ),
        "playstyle_tips": (
            "W（影分身）使用後の長いCD（序盤20秒前後）が最大の反撃ウィンドウ。"
            "レベル6前にシーカーアームガードを検討し、ロームされたら即ミッシングピンを徹底する。"
        ),
        "source": "seed",
        "patch_version": DEFAULT_FALLBACK_PATCH,
    },
    {
        "champion_id": "darius",
        "champion_name": "Darius",
        "lane": "Top",
        "recommended_counters": ["Vayne", "Quinn", "Yorick", "MonkeyKing"],
        "counter_reasons": (
            "レンジドのカイトでE（捕縛）の射程外を維持でき、"
            "ヨリックのグールやウーコンの分身は出血スタック蓄積とスキル命中を阻害できる。"
        ),
        "do_not_pick": ["Sion", "Garen", "Nasus", "Nautilus"],
        "do_not_pick_reasons": (
            "序盤の機動力に乏しい近接タンク・ファイターは出血5スタックを簡単に許し、"
            "確定ダメージRの連鎖から抜け出せない。"
        ),
        "playstyle_tips": (
            "Qの外周ブレードを避ける（内側に入れば回復と出血を防げる）。"
            "出血3スタック以上の殴り合いは避け、ゴーストのCDを必ず管理する。"
        ),
        "source": "seed",
        "patch_version": DEFAULT_FALLBACK_PATCH,
    },
    {
        "champion_id": "ahri",
        "champion_name": "Ahri",
        "lane": "Mid",
        "recommended_counters": ["Yasuo", "Sylas", "Tristana", "Viktor"],
        "counter_reasons": (
            "ヤスオは風の壁でE（チャーム）とQを無効化でき、"
            "サイラスやトリスターナは序盤のショートトレードとオールイン火力で上回れる。"
        ),
        "do_not_pick": ["Lux", "Taliyah", "Velkoz"],
        "do_not_pick_reasons": (
            "R（スピリットラッシュ）の3回ブリンクで遅いスキルショットを容易に回避され、"
            "キャッチから一方的にキルを取られやすい。"
        ),
        "playstyle_tips": (
            "常に自軍ミニオンを盾にしてチャーム（E）を遮る。"
            "Eを外した直後の12秒前後が最も強いトレードタイミング。"
        ),
        "source": "seed",
        "patch_version": DEFAULT_FALLBACK_PATCH,
    },
    {
        "champion_id": "pantheon",
        "champion_name": "Pantheon",
        "lane": "Top / Mid / Support",
        "recommended_counters": ["Ornn", "Malphite", "Gragas", "Morgana"],
        "counter_reasons": (
            "高耐久タンクやディスエンゲージ持ちは強化Wからのバーストを耐え切り、"
            "レベル6以降の集団戦・スケーリングで大きく優位に立てる。"
        ),
        "do_not_pick": ["Yasuo", "Kassadin", "TwistedFate"],
        "do_not_pick_reasons": (
            "対象指定スタン（W）と前方完全無敵（E）により、序盤の柔らかい近接や"
            "バースト依存チャンピオンは反撃できず主導権を失う。"
        ),
        "playstyle_tips": (
            "レベル1〜3の強化Wオールインを警戒し、スタックが溜まっている時は無理にCSを追わない。"
            "E（イージスの猛攻）の盾が消えるのを待ってから主力スキルを撃つ。"
        ),
        "source": "seed",
        "patch_version": DEFAULT_FALLBACK_PATCH,
    },
    {
        "champion_id": "yone",
        "champion_name": "Yone",
        "lane": "Mid / Top",
        "recommended_counters": ["Renekton", "Pantheon", "Vex", "Akali"],
        "counter_reasons": (
            "レネクトンやパンテオンはE使用時のトレードをスタンで強制中断でき、"
            "ヴェックスはQ3・Eのブリンクにパッシブ恐怖を刺せる。"
        ),
        "do_not_pick": ["Lux", "Xerath", "AurelionSol"],
        "do_not_pick_reasons": (
            "E＋Q3＋Rの長距離エンゲージに対して自衛手段が乏しく、"
            "レーンが長いと追撃を振り切れない。"
        ),
        "playstyle_tips": (
            "Qの3段目（つむじ風）保持中は距離を取り、E（縛魂の解放）を使った後は"
            "戻り位置を意識しつつCDの長い序盤（22秒）に強気でゾーニングする。"
        ),
        "source": "seed",
        "patch_version": DEFAULT_FALLBACK_PATCH,
    },
    {
        "champion_id": "irelia",
        "champion_name": "Irelia",
        "lane": "Top / Mid",
        "recommended_counters": ["Jax", "Vex", "Sett", "Malphite"],
        "counter_reasons": (
            "ジャックスEの通常攻撃回避やセトの近接殴り合い性能は、"
            "パッシブ最大スタック時のイレリアに対しても正面から打ち勝てる。"
        ),
        "do_not_pick": ["Yorick", "Lux", "Syndra"],
        "do_not_pick_reasons": (
            "移動手段の乏しいメイジやペット依存チャンプはQリセットの起点にされ、"
            "一度Eが当たるとそのままキルまで持ち込まれやすい。"
        ),
        "playstyle_tips": (
            "体力の低い自軍ミニオンの近くに立たない（Qリセットの踏み台にされる）。"
            "パッシブ4スタック時は下がり、スタックが切れた直後に仕掛ける。"
        ),
        "source": "seed",
        "patch_version": DEFAULT_FALLBACK_PATCH,
    },
]

# ロール別の初期ピックプール（ユーザーがUIから自由にカスタマイズ可能）
DEFAULT_ROLE_POOLS: dict[str, list[str]] = {
    "TOP": ["malphite", "renekton", "garen"],
    "JG": ["leesin", "viego", "amumu"],
    "MID": ["ahri", "vex", "malphite"],
    "BOT": ["jinx", "kaisa", "ezreal"],
    "SUP": ["nautilus", "thresh", "leona"],
}

# ロール別の高ピック率・定番対面チャンピオン（各レーン12体、ワンクリック選択・補充用）
DEFAULT_ROLE_OPPONENTS: dict[str, list[str]] = {
    "TOP": [
        "aatrox", "darius", "mordekaiser", "sett", "jax", "camille",
        "garen", "renekton", "malphite", "irelia", "fiora", "ambessa",
    ],
    "JG": [
        "leesin", "viego", "khazix", "graves", "kayn", "ekko",
        "vi", "jarvaniv", "nocturne", "hecarim", "amumu", "diana",
    ],
    "MID": [
        "ahri", "sylas", "yasuo", "yone", "zed", "akali",
        "syndra", "orianna", "hwei", "viktor", "lux", "leblanc",
    ],
    "BOT": [
        "kaisa", "jinx", "ezreal", "caitlyn", "jhin", "missfortune",
        "lucian", "vayne", "ashe", "smolder", "tristana", "samira",
    ],
    "SUP": [
        "thresh", "nautilus", "lulu", "lux", "karma", "leona",
        "blitzcrank", "nami", "pyke", "morgana", "rakan", "milio",
    ],
}
