"""チャンピオン名のカタカナ・ひらがな・略称・誤字を正規化するモジュール（純粋ロジック）。"""

from __future__ import annotations

import difflib
import re

# よく使われる略称・表記揺れ・誤字を含む基本マッピング（小文字のchampion_idへ正規化）
BUILTIN_ALIASES: dict[str, str] = {
    # Mid / Assassin / Mage
    "ヤスオ": "yasuo",
    "ヤスヲ": "yasuo",
    "ヨネ": "yone",
    "ゼド": "zed",
    "ゼト": "zed",
    "アカリ": "akali",
    "カタリナ": "katarina",
    "カタ": "katarina",
    "ルブラン": "leblanc",
    "lb": "leblanc",
    "サイラス": "sylas",
    "エコー": "ekko",
    "フィズ": "fizz",
    "キヤナ": "qiyana",
    "アーリ": "ahri",
    "ヴェックス": "vex",
    "ベックス": "vex",
    "シンドラ": "syndra",
    "オリアナ": "orianna",
    "ゾーイ": "zoe",
    "ビクター": "viktor",
    "ヴィクトル": "viktor",
    "アニビア": "anivia",
    "ヴァルス": "varus",
    "ヴェールズ": "varus",
    "ヴェルコズ": "velkoz",
    "ベルコズ": "velkoz",
    "ラックス": "lux",
    "ゼラス": "xerath",
    "コーキ": "corki",
    "ジェイス": "jayce",
    "ガリオ": "galio",
    "ツイステッドフェイト": "twistedfate",
    "tf": "twistedfate",
    "リサンドラ": "lissandra",
    "ベイガー": "veigar",
    "ジグス": "ziggs",
    "タリヤ": "taliyah",
    "カサディン": "kassadin",
    "オレリオンソル": "aurelionsol",
    "asol": "aurelionsol",
    "フェイ": "hwei",
    "オーロラ": "aurora",
    "メル": "mel",
    "ナフィーリ": "naafiri",
    # Top
    "ダリウス": "darius",
    "ダリアス": "darius",
    "ガレン": "garen",
    "エイトロックス": "aatrox",
    "アートロックス": "aatrox",
    "アンベッサ": "ambessa",
    "カサンテ": "ksante",
    "パンテオン": "pantheon",
    "パンテ": "pantheon",
    "レネクトン": "renekton",
    "レネク": "renekton",
    "マルファイト": "malphite",
    "マルファ": "malphite",
    "フィオラ": "fiora",
    "イレリア": "irelia",
    "リヴェン": "riven",
    "リベン": "riven",
    "カミール": "camille",
    "オーン": "ornn",
    "サイオン": "sion",
    "ジャックス": "jax",
    "セト": "sett",
    "モルデカイザー": "mordekaiser",
    "モルデ": "mordekaiser",
    "トリンダメア": "tryndamere",
    "トリン": "tryndamere",
    "ガングプランク": "gangplank",
    "gp": "gangplank",
    "ポッピー": "poppy",
    "ナサス": "nasus",
    "クイン": "quinn",
    "クレッド": "kled",
    "ケネン": "kennen",
    "ヨリック": "yorick",
    "ウーコン": "monkeyking",
    "wukong": "monkeyking",
    "グラガス": "gragas",
    # Jungle
    "リーシン": "leesin",
    "リー": "leesin",
    "カジックス": "khazix",
    "ヴィエゴ": "viego",
    "ビエゴ": "viego",
    "アムム": "amumu",
    "ヴァイ": "vi",
    "ケイン": "kayn",
    "ジャーヴァン": "jarvaniv",
    "j4": "jarvaniv",
    "グレイブス": "graves",
    "キンドレッド": "kindred",
    "ニダリー": "nidalee",
    "マスターイー": "masteryi",
    "yi": "masteryi",
    "ブライアー": "briar",
    "ノクターン": "nocturne",
    "ヘカリム": "hecarim",
    "ダイアナ": "diana",
    "リリア": "lillia",
    "ワーウィック": "warwick",
    "ww": "warwick",
    # Bot (ADC)
    "ジンクス": "jinx",
    "スモルダー": "smolder",
    "ユナラ": "yunara",
    "カイサ": "kaisa",
    "ルシアン": "lucian",
    "ヴェイン": "vayne",
    "ベイン": "vayne",
    "エズリアル": "ezreal",
    "エズ": "ezreal",
    "サミーラ": "samira",
    "サミラ": "samira",
    "サムィラ": "samira",
    "ケイトリン": "caitlyn",
    "ケイト": "caitlyn",
    "アッシュ": "ashe",
    "トリスターナ": "tristana",
    "トリス": "tristana",
    "ジン": "jhin",
    "ミスフォーチュン": "missfortune",
    "mf": "missfortune",
    "ザヤ": "xayah",
    "ドレイヴン": "draven",
    # Support
    "スレッシュ": "thresh",
    "ブリッツクランク": "blitzcrank",
    "ブリッツ": "blitzcrank",
    "レオナ": "leona",
    "ノーチラス": "nautilus",
    "ノーチ": "nautilus",
    "スウェイン": "swain",
    "モルガナ": "morgana",
    "ルル": "lulu",
    "ナミ": "nami",
    "ソラカ": "soraka",
    "ラカン": "rakan",
    "パイク": "pyke",
    "カルマ": "karma",
    "バード": "bard",
    "ブラウム": "braum",
    "ミリオ": "milio",
    "レナータ": "renata",
    "セナ": "senna",
    "セラフィーン": "seraphine",
}

# オフライン時でも代表的なチャンピオンのData Dragon正規IDへ解決するための辞書
BUILTIN_PROPER_IDS: dict[str, str] = {
    "aurelionsol": "AurelionSol",
    "blitzcrank": "Blitzcrank",
    "chogath": "Chogath",
    "drmundo": "DrMundo",
    "jarvaniv": "JarvanIV",
    "kaisa": "Kaisa",
    "khazix": "Khazix",
    "kogmaw": "KogMaw",
    "ksante": "KSante",
    "leblanc": "Leblanc",
    "leesin": "LeeSin",
    "masteryi": "MasterYi",
    "missfortune": "MissFortune",
    "monkeyking": "MonkeyKing",
    "reksai": "RekSai",
    "renata": "Renata",
    "tahmkench": "TahmKench",
    "twistedfate": "TwistedFate",
    "velkoz": "Velkoz",
    "xinzhao": "XinZhao",
}

_PUNCT_RE = re.compile(r"[・＝='’\.\-\s_]+")
_SHORT_LATIN_RE = re.compile(r"^[a-z0-9]{1,3}$")


def hiragana_to_katakana(text: str) -> str:
    """ひらがなをカタカナへ変換する。"""
    return "".join(
        chr(ord(c) + 0x60) if "\u3041" <= c <= "\u3096" else c for c in text
    )


def normalize_key(text: str) -> str:
    """検索比較用にひらがな→カタカナ、小文字化、記号除去を行う。"""
    kata = hiragana_to_katakana(text.strip()).lower()
    return _PUNCT_RE.sub("", kata)


class ChampionResolver:
    """Data Dragon 辞書と独自エイリアス辞書を組み合わせてチャンピオンIDを解決する。"""

    def __init__(self, ddragon_champions: dict[str, dict] | None = None) -> None:
        self._alias_to_id: dict[str, str] = {}
        self._id_to_proper: dict[str, str] = dict(BUILTIN_PROPER_IDS)
        self._id_to_ja: dict[str, str] = {}
        self._load_builtins()
        if ddragon_champions:
            self.update_from_ddragon(ddragon_champions)

    def _load_builtins(self) -> None:
        for alias, champ_id in BUILTIN_ALIASES.items():
            norm = normalize_key(alias)
            self._alias_to_id[norm] = champ_id
            self._alias_to_id[champ_id] = champ_id
            if champ_id not in self._id_to_proper:
                self._id_to_proper[champ_id] = champ_id.capitalize()
            # 最初のカタカナ表記を仮の日本語名として保持（Data Dragonロードで上書きされる）
            if champ_id not in self._id_to_ja and not alias.isascii():
                self._id_to_ja[champ_id] = alias

    def update_from_ddragon(self, ddragon_champions: dict[str, dict]) -> None:
        """Data Dragon の `data` 辞書から全チャンピオンの正式名・日本語名を登録する。"""
        for ddragon_id, info in ddragon_champions.items():
            lower_id = ddragon_id.lower()
            self._id_to_proper[lower_id] = ddragon_id
            self._alias_to_id[lower_id] = lower_id

            ja_name = str(info.get("name", "")).strip()
            if ja_name:
                self._id_to_ja[lower_id] = ja_name
                self._alias_to_id[normalize_key(ja_name)] = lower_id

            en_name = str(info.get("id", "")).strip()
            if en_name:
                self._alias_to_id[normalize_key(en_name)] = lower_id

    def proper_id(self, champion_id: str) -> str:
        """小文字の champion_id を Data Dragon 正規の大文字小文字IDへ変換する。"""
        cid = champion_id.strip().lower()
        return self._id_to_proper.get(cid, cid.capitalize())

    def ja_name(self, champion_id: str) -> str:
        """champion_id の日本語表示名を返す。"""
        cid = champion_id.strip().lower()
        return self._id_to_ja.get(cid, self.proper_id(cid))

    def is_known(self, champion_id: str) -> bool:
        return champion_id.strip().lower() in self._id_to_proper

    def resolve(self, raw_name: str) -> str | None:
        """単一のチャンピオン名入力を正規の champion_id (小文字) へ解決する。"""
        norm = normalize_key(raw_name)
        if not norm:
            return None

        # 1. 完全一致
        if norm in self._alias_to_id:
            return self._alias_to_id[norm]

        # 2. 文字列内に既知チャンピオン名が含まれる場合（最長一致優先）
        matches = self.extract_champions(raw_name)
        if matches:
            return matches[0]

        # 3. 誤字・表記揺れへのファジーマッチ（誤爆防止のため高めのしきい値）
        if len(norm) >= 2:
            keys = [k for k in self._alias_to_id if len(k) >= 2]
            close = difflib.get_close_matches(norm, keys, n=1, cutoff=0.75)
            if close:
                return self._alias_to_id[close[0]]

        return None

    def resolve_or_lower(self, raw_name: str) -> str:
        """解決できれば正規champion_id、できなければ小文字トリム文字列を返す。"""
        return self.resolve(raw_name) or raw_name.strip().lower()

    def resolve_role_map(
        self, role_map: dict[str, list[str]] | None
    ) -> dict[str, list[str]] | None:
        """ロール別チャンピオン名辞書（日本語混在可）を正規ID一覧へ一括変換する。"""
        if role_map is None:
            return None
        return {
            role: [self.resolve_or_lower(c) for c in champs if c.strip()]
            for role, champs in role_map.items()
        }

    def extract_champions(self, text: str) -> list[str]:
        """文章中から言及されているチャンピオンIDを出現順（重複排除）で抽出する。"""
        # 記号のみ削除しつつ空白は区切りとして保持することで、英字と日本語で同一座標系を使う
        unified = re.sub(r"[・＝='’\.\-_]+", "", hiragana_to_katakana(text).lower())
        if not unified.strip():
            return []

        found: list[tuple[int, int, str]] = []
        sorted_items = sorted(
            self._alias_to_id.items(), key=lambda kv: len(kv[0]), reverse=True
        )

        occupied: set[int] = set()
        for key, champ_id in sorted_items:
            if len(key) < 2:
                continue
            if _SHORT_LATIN_RE.match(key):
                pattern = rf"(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])"
            elif key.isascii():
                pattern = rf"(?<![a-z]){re.escape(key)}(?![a-z])"
            else:
                pattern = re.escape(key)

            for m in re.finditer(pattern, unified):
                start, end = m.span()
                if any(pos in occupied for pos in range(start, end)):
                    continue
                occupied.update(range(start, end))
                found.append((start, -len(key), champ_id))

        found.sort(key=lambda item: (item[0], item[1]))
        ordered: list[str] = []
        for _, _, cid in found:
            if cid not in ordered:
                ordered.append(cid)
        return ordered
