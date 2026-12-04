"""アプリケーション全体で共有するPydanticデータモデル定義。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

RoleType = Literal["TOP", "JG", "MID", "BOT", "SUP"]
DraftSide = Literal["blue", "red"]
MAX_TEAM_PRESETS = 10
MAX_TEAM_ROLE_POOL = 10
MAX_BANS_PER_SIDE = 5
MatchupSource = Literal["seed", "user", "ai"]
FreshnessStatus = Literal["fresh", "stale", "seed", "changed", "missing"]


class SkillInfo(BaseModel):
    """チャンピオンのパッシブ・Q/W/E/Rスキル情報。"""

    key: str
    name: str
    cooldown: str = "-"
    cost: str = "-"
    range: str = "-"
    description: str = ""


class ChampionStats(BaseModel):
    """チャンピオンの基礎ステータス。"""

    hp: float = 0
    hp_per_level: float = 0
    armor: float = 0
    armor_per_level: float = 0
    mr: float = 0
    mr_per_level: float = 0
    ad: float = 0
    ad_per_level: float = 0
    attack_range: float = 0
    move_speed: float = 0


class ChampionSummary(BaseModel):
    """一覧・検索用の軽量チャンピオン情報。"""

    id: str
    ddragon_id: str
    name_ja: str
    title_ja: str = ""
    icon_url: str
    splash_url: str
    roles: list[RoleType] = Field(default_factory=list)


class ChampionDetail(ChampionSummary):
    """基礎ステータス・スキル詳細を含むチャンピオン情報。"""

    patch_version: str
    resource: str = "マナ"
    stats: ChampionStats = Field(default_factory=ChampionStats)
    skills: list[SkillInfo] = Field(default_factory=list)


class PatchDiffItem(BaseModel):
    """前パッチとのステータス・スキルCD変更差分1件。"""

    field: str
    before: str
    after: str


class FreshnessInfo(BaseModel):
    """マッチアップデータの鮮度ステータス。"""

    status: FreshnessStatus
    label: str
    record_patch: str | None = None
    latest_patch: str
    patch_gap: int | None = None
    has_balance_change: bool = False
    balance_changes: list[PatchDiffItem] = Field(default_factory=list)


class MatchupRecord(BaseModel):
    """対面チャンピオン別の対策レコード。"""

    champion_id: str
    champion_name: str
    lane: str = "Mid"
    recommended_counters: list[str] = Field(default_factory=list)
    counter_reasons: str = ""
    do_not_pick: list[str] = Field(default_factory=list)
    do_not_pick_reasons: str = ""
    playstyle_tips: str = ""
    source: MatchupSource = "seed"
    patch_version: str = ""
    updated_at: str = ""


class MatchupUpsertRequest(BaseModel):
    """UIからのマッチアップ手動登録・編集リクエスト。"""

    champion_name: str | None = None
    lane: str = "Mid"
    recommended_counters: list[str] = Field(default_factory=list)
    counter_reasons: str = ""
    do_not_pick: list[str] = Field(default_factory=list)
    do_not_pick_reasons: str = ""
    playstyle_tips: str = ""


class PoolMatchItem(BaseModel):
    """自分のロール別持ちチャンプと対面との相性評価（0トークン判定）。"""

    champion_id: str
    ddragon_id: str
    name_ja: str
    icon_url: str
    verdict: Literal["good", "bad", "neutral"]
    reason: str


class StatComparisonRow(BaseModel):
    """1v1 ステータス比較の1行。"""

    label: str
    my_value: str
    opponent_value: str
    advantage: Literal["me", "opponent", "even"]


class HeadToHeadComparison(BaseModel):
    """自分の持ちチャンプ vs 対面チャンプの 0トークン1v1比較データ。"""

    my_champion: ChampionDetail
    opponent: ChampionDetail
    stat_rows: list[StatComparisonRow] = Field(default_factory=list)
    cooldown_notes: list[str] = Field(default_factory=list)


class UiSettings(BaseModel):
    """画面デザインとチャンピオンヒーロー表示のユーザー設定。"""

    theme: Literal["hextech", "deepblue", "light"] = "hextech"
    density: Literal["comfortable", "compact"] = "comfortable"
    font_size: Literal["sm", "md", "lg"] = "md"
    hero_mode: Literal["normal", "compact", "collapsed"] = "normal"


class UserProfile(BaseModel):
    """ローカルユーザーのロール別ピックプール・設定。"""

    active_role: RoleType = "MID"
    role_pools: dict[str, list[str]] = Field(default_factory=dict)
    role_opponents: dict[str, list[str]] = Field(default_factory=dict)
    ui_settings: UiSettings = Field(default_factory=UiSettings)
    rank_tier: str = ""
    notes: str = ""
    updated_at: str = ""


class UserProfileUpdate(BaseModel):
    """プロフィール更新リクエスト（部分更新可）。"""

    active_role: RoleType | None = None
    role_pools: dict[str, list[str]] | None = None
    role_opponents: dict[str, list[str]] | None = None
    ui_settings: UiSettings | None = None
    rank_tier: str | None = None
    notes: str | None = None


class ChampionOverviewResponse(BaseModel):
    """0トークンで返すチャンピオン詳細＋対策＋鮮度＋持ちチャンプ相性。"""

    champion: ChampionDetail
    matchup: MatchupRecord | None = None
    freshness: FreshnessInfo
    active_role: RoleType
    pool_matches: list[PoolMatchItem] = Field(default_factory=list)
    head_to_head: HeadToHeadComparison | None = None


class CoachAdviceStructured(BaseModel):
    """AIから単発Structured Outputで受け取る簡潔・高密度なアドバイス。"""

    headline: str = Field(description="結論を一言で表す見出し（日本語・35文字以内）")
    recommended_picks: list[str] = Field(
        default_factory=list,
        description="推奨ピック候補（日本語名または英語名、最大4体）",
    )
    avoid_picks: list[str] = Field(
        default_factory=list,
        description="避けるべき不利ピック（最大3体）",
    )
    lane_plan: list[str] = Field(
        default_factory=list,
        description="レーン戦・ウェーブ管理の具体手順（箇条書き2〜4点）",
    )
    cooldown_punish: list[str] = Field(
        default_factory=list,
        description="提供されたスキルCD実数値を踏まえたスキル交換・仕掛けタイミング（2〜3点）",
    )
    power_spikes: list[str] = Field(
        default_factory=list,
        description="レベル・アイテムパワースパイクと警戒時間帯（1〜3点）",
    )
    macro_tips: list[str] = Field(
        default_factory=list,
        description="ローム・視界・集団戦での役割（1〜2点）",
    )


class MatchupGenerationPayload(BaseModel):
    """未登録チャンピオンの対策データ生成用Structured Outputスキーマ。"""

    lane: str = Field(description="主なレーン（例: Mid, Top, Jungle, Bot, Support）")
    recommended_counters: list[str] = Field(
        description="この対面に有利な推奨カウンターチャンピオン英語名（3〜5体）"
    )
    counter_reasons: str = Field(description="推奨カウンターが有利な理由（日本語・簡潔に2〜3文）")
    do_not_pick: list[str] = Field(
        description="この対面に不利なNGピック英語名（2〜4体。推奨カウンターと重複禁止）"
    )
    do_not_pick_reasons: str = Field(description="NGピックが不利な理由（日本語・簡潔に2文）")
    playstyle_tips: str = Field(
        description="プロ視点のウェーブ管理・CD管理・スパイク対策（日本語・3〜4文）"
    )


class TeamPreset(BaseModel):
    """登録済みチーム（最大10チーム・ロール別得意プール1〜10体）。"""

    id: str
    name: str
    role_pools: dict[str, list[str]] = Field(
        default_factory=lambda: {"TOP": [], "JG": [], "MID": [], "BOT": [], "SUP": []}
    )
    notes: str = ""
    updated_at: str = ""


class TeamPresetUpsert(BaseModel):
    """チーム登録・更新リクエスト。"""

    name: str
    role_pools: dict[str, list[str]] = Field(
        default_factory=lambda: {"TOP": [], "JG": [], "MID": [], "BOT": [], "SUP": []}
    )
    notes: str = ""


class TeamPresetListResponse(BaseModel):
    """登録済みチーム一覧レスポンス。"""

    max_teams: int = MAX_TEAM_PRESETS
    teams: list[TeamPreset] = Field(default_factory=list)


class TeamSlotItem(BaseModel):
    """番号付きチームスロット（1〜10、チーム名不要）。"""

    slot: int
    team_id: str
    role_pools: dict[str, list[str]] = Field(
        default_factory=lambda: {"TOP": [], "JG": [], "MID": [], "BOT": [], "SUP": []}
    )
    has_data: bool = False
    updated_at: str = ""


class TeamSlotListResponse(BaseModel):
    """1〜10番のチームスロット一覧レスポンス。"""

    slots: list[TeamSlotItem] = Field(default_factory=list)


class TeamSlotSaveRequest(BaseModel):
    """指定番号（1〜10）のチームスロットを保存するリクエスト。"""

    role_pools: dict[str, list[str]] = Field(
        default_factory=lambda: {"TOP": [], "JG": [], "MID": [], "BOT": [], "SUP": []}
    )


class TeamDraft(BaseModel):
    """5v5 チーム編成（自チーム5ロール・敵チーム5ロール・サイド・BAN10枠・紐付けチームID）。"""

    my_role: RoleType = "MID"
    ally_side: DraftSide = "blue"
    ally_team_id: str | None = None
    enemy_team_id: str | None = None
    ally: dict[str, str | None] = Field(
        default_factory=lambda: {"TOP": None, "JG": None, "MID": None, "BOT": None, "SUP": None}
    )
    enemy: dict[str, str | None] = Field(
        default_factory=lambda: {"TOP": None, "JG": None, "MID": None, "BOT": None, "SUP": None}
    )
    ally_bans: list[str] = Field(default_factory=list)
    enemy_bans: list[str] = Field(default_factory=list)
    updated_at: str = ""


class TeamDraftUpdate(BaseModel):
    """5v5 チーム編成の部分更新リクエスト。"""

    my_role: RoleType | None = None
    ally_side: DraftSide | None = None
    ally_team_id: str | None = None
    enemy_team_id: str | None = None
    ally: dict[str, str | None] | None = None
    enemy: dict[str, str | None] | None = None
    ally_bans: list[str] | None = None
    enemy_bans: list[str] | None = None


class DraftSwapRequest(BaseModel):
    """ロール入れ替え（スワップ）リクエスト。"""

    side: Literal["ally", "enemy", "both"] = "enemy"
    role_a: RoleType
    role_b: RoleType


class DraftApplyTeamRequest(BaseModel):
    """登録済みチームを自チームまたは敵チームへセットするリクエスト。"""

    side: Literal["ally", "enemy"]
    team_id: str | None = None
    fill_picks: bool = True


class DraftRolePrediction(BaseModel):
    """0トークン算出：BAN状況を踏まえたロール別の敵Pick予想。"""

    role: RoleType
    locked_pick: str | None = None
    primary_pick: str | None = None
    primary_banned: bool = False
    predicted_candidates: list[str] = Field(default_factory=list)
    banned_from_pool: list[str] = Field(default_factory=list)
    pool_depleted: bool = False
    note: str = ""


class DraftLocalInsights(BaseModel):
    """0トークン算出：現在の編成・BAN・両チームプールからの即時戦略インサイト。"""

    ally_side: DraftSide = "blue"
    ally_team_name: str = "自チーム"
    enemy_team_name: str = "敵チーム"
    enemy_pick_predictions: list[DraftRolePrediction] = Field(default_factory=list)
    target_ban_suggestions: list[str] = Field(default_factory=list)
    enemy_ban_threats: list[str] = Field(default_factory=list)
    contested_champions: list[str] = Field(default_factory=list)
    banned_enemy_mains: list[str] = Field(default_factory=list)


class DraftStrategyRequest(BaseModel):
    """BAN/Pick戦略・敵Pick予想・拡張チャンプ提案のリクエスト。"""

    force_refresh: bool = False
    use_web_search: bool = False


class PickOrderStep(BaseModel):
    """Blue/Red サイドに応じた実戦Pick順の1ステップ。"""

    phase: str = Field(description="例: B1 / R1-R2 / B2-B3 / R3 / B4-B5 / R4-R5")
    role: str = Field(description="担当ロール（TOP / JG / MID / BOT / SUP / FLEX）")
    champion: str = Field(description="推奨チャンピオン名（日本語）")
    reason: str = Field(description="この順でPickする理由・カウンター/誘導意図")


class PoolExpansionItem(BaseModel):
    """使えるとチームの戦略の幅が広がるおすすめチャンピオン。"""

    role: str = Field(description="ロール（TOP / JG / MID / BOT / SUP）")
    champion: str = Field(description="おすすめチャンピオン名（日本語）")
    reason: str = Field(description="現状のプールに対してどんな戦略の幅が広がるか")


class DraftStrategyStructured(BaseModel):
    """Gemini Structured Output 用の BAN/Pick 戦略スキーマ。"""

    headline: str = Field(description="今回のドラフト全体方針の一言まとめ")
    enemy_ban_predictions: list[str] = Field(
        default_factory=list,
        description="自チーム構成から予想される敵チームのBAN予想（2〜4件）",
    )
    enemy_pick_predictions: list[str] = Field(
        default_factory=list,
        description="現在のBAN状況を踏まえた敵チームの各レーンPick予想・代替ピボット予測（3〜5件）",
    )
    our_ban_strategy: list[str] = Field(
        default_factory=list,
        description="自チームが優先すべきBAN対象と理由（2〜5件）",
    )
    ban_bait_tactics: list[str] = Field(
        default_factory=list,
        description="BAN誘導・あえて残してカウンター/先出しを誘う駆け引き（2〜3件）",
    )
    pick_order_plan: list[PickOrderStep] = Field(
        default_factory=list,
        description="Blue/Redサイドに応じた実戦Pick順の推奨プラン",
    )
    pool_expansion: list[PoolExpansionItem] = Field(
        default_factory=list,
        description="使えると自チームの戦略の幅が大きく広がるおすすめ習得チャンピオン（3〜5件）",
    )


class DraftStrategyResponse(BaseModel):
    """ハイブリッド BAN/Pick 戦略提案レスポンス。"""

    mode: Literal["ai_strategy", "ai_cache", "deterministic", "error"]
    used_ai: bool = False
    cache_hit: bool = False
    used_web_search: bool = False
    patch_version: str = ""
    ally_side: DraftSide = "blue"
    local_insights: DraftLocalInsights
    strategy: DraftStrategyStructured | None = None
    summary_text: str = ""
    error_code: str | None = None
    error_retryable: bool = False
    tokens_used: int = 0
    prompt_tokens: int = 0
    output_tokens: int = 0


class OpponentPresetRequest(BaseModel):
    """各レーンの高ピック率・定番対面プリセットを補充／リセットするリクエスト。"""

    role: RoleType | None = None
    overwrite: bool = False


class CoachRequest(BaseModel):
    """ハイブリッド相談エンドポイント（/api/coach）のリクエスト。"""

    message: str = ""
    role: RoleType | None = None
    opponent_id: str | None = None
    my_champion_id: str | None = None
    use_draft: bool = False
    force_ai: bool = False
    force_refresh: bool = False
    use_web_search: bool = False


class CoachResponse(BaseModel):
    """ハイブリッド相談エンドポイントのレスポンス。"""

    mode: Literal["deterministic", "ai_matchup_generated", "ai_custom", "ai_cache", "error"]
    used_ai: bool = False
    cache_hit: bool = False
    used_web_search: bool = False
    patch_version: str = ""
    active_role: RoleType = "MID"
    opponent: ChampionDetail | None = None
    my_champion: ChampionDetail | None = None
    matchup: MatchupRecord | None = None
    freshness: FreshnessInfo | None = None
    pool_matches: list[PoolMatchItem] = Field(default_factory=list)
    head_to_head: HeadToHeadComparison | None = None
    advice: CoachAdviceStructured | None = None
    summary_text: str = ""
    error_code: str | None = None
    error_retryable: bool = False
    tokens_used: int = 0
    prompt_tokens: int = 0
    output_tokens: int = 0


class TokenUsageSummary(BaseModel):
    """トークン消費サマリ。"""

    today_calls: int = 0
    today_tokens: int = 0
    total_calls: int = 0
    total_tokens: int = 0
    by_purpose: dict[str, int] = Field(default_factory=dict)


class ApiKeyItem(BaseModel):
    """UI表示用のマスク済みAPIトークン（キー）情報。生のキーは返さない。"""

    id: str
    label: str
    masked_key: str
    is_active: bool = False
    created_at: str = ""


class ApiKeyCreateRequest(BaseModel):
    """APIトークン新規登録リクエスト。"""

    label: str = Field(min_length=1, max_length=60)
    api_key: str = Field(min_length=4, max_length=256)
    activate: bool = True


class ApiKeyModeRequest(BaseModel):
    """環境変数キーへ戻す、またはAPIトークンを解除（AIオフ）するリクエスト。"""

    mode: Literal["env", "none"]


class ApiKeyListResponse(BaseModel):
    """登録済みAPIトークン一覧と現在の有効状態。"""

    active_source: Literal["saved", "env", "none"]
    active_key_id: str | None = None
    active_label: str = "未設定"
    active_masked: str = ""
    env_key_available: bool = False
    env_key_masked: str = ""
    items: list[ApiKeyItem] = Field(default_factory=list)


class TokenStatusResponse(BaseModel):
    """設定モーダル向けのトークン・AI設定状況サマリ。"""

    ai_configured: bool
    active_token_source: Literal["saved", "env", "none"] = "none"
    active_token_label: str = "未設定"
    active_token_masked: str = ""
    model: str
    patch_check_ttl_hours: int
    ai_cache_ttl_days: int
    ai_cache_count: int
    matchup_count: int
    usage: TokenUsageSummary


class PatchCheckResponse(BaseModel):
    """パッチ最新確認レスポンス。"""

    latest_patch: str
    previous_patch: str | None = None
    updated: bool = False
    checked_at: str
    champion_count: int = 0
