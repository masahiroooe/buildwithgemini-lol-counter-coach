"""0トークンで実行する決定論的な分析ロジック（鮮度判定・持ちチャンプ突合・1v1比較・文脈圧縮）。"""

from __future__ import annotations

import re

from app.data.ddragon import DataDragonClient, compute_patch_gap
from app.models import (
    ChampionDetail,
    FreshnessInfo,
    HeadToHeadComparison,
    MatchupRecord,
    PoolMatchItem,
    StatComparisonRow,
)

_FIRST_NUM_RE = re.compile(r"(\d+(?:\.\d+)?)")


def _extract_level1_cd(cd_str: str) -> float | None:
    """'26/24/22/20/18s' のような文字列からレベル1時点のCD秒数を取り出す。"""
    if not cd_str or cd_str == "-":
        return None
    m = _FIRST_NUM_RE.search(cd_str)
    return float(m.group(1)) if m else None


def evaluate_freshness(
    ddragon: DataDragonClient,
    champion_id: str,
    matchup: MatchupRecord | None,
) -> FreshnessInfo:
    """マッチアップデータの鮮度および前パッチとの数値変更有無を0トークンで判定する。"""
    latest = ddragon.latest_patch
    proper = ddragon.resolver.proper_id(champion_id)

    if matchup is None:
        return FreshnessInfo(
            status="missing",
            label="未登録（再分析または手動登録が可能）",
            record_patch=None,
            latest_patch=latest,
            patch_gap=None,
            has_balance_change=False,
            balance_changes=[],
        )

    rec_patch = matchup.patch_version or None
    gap = compute_patch_gap(rec_patch, latest)

    # レコード作成時パッチ（または直前パッチ）とのステータス・スキルCD差分を検査
    diff_base = rec_patch if rec_patch and rec_patch != latest else ddragon.previous_patch
    changes = ddragon.compute_patch_diff(proper, from_patch=diff_base, to_patch=latest)

    if changes:
        return FreshnessInfo(
            status="changed",
            label=f"⚡ バランス変更あり（{diff_base} → {latest}・更新推奨）",
            record_patch=rec_patch,
            latest_patch=latest,
            patch_gap=gap,
            has_balance_change=True,
            balance_changes=changes,
        )

    if matchup.source == "seed" and (gap is None or gap > 0):
        return FreshnessInfo(
            status="seed",
            label=f"📌 初期データ（Patch {rec_patch or '不明'}）",
            record_patch=rec_patch,
            latest_patch=latest,
            patch_gap=gap,
            has_balance_change=False,
            balance_changes=[],
        )

    if gap is not None and gap >= 1:
        return FreshnessInfo(
            status="stale",
            label=f"⚠️ 旧パッチ {rec_patch} の情報（{gap}パッチ前）",
            record_patch=rec_patch,
            latest_patch=latest,
            patch_gap=gap,
            has_balance_change=False,
            balance_changes=[],
        )

    source_tag = {"user": "手動", "ai": "AI分析", "seed": "初期"}.get(matchup.source, "")
    return FreshnessInfo(
        status="fresh",
        label=f"✅ 最新パッチ {latest}（{source_tag}）",
        record_patch=rec_patch or latest,
        latest_patch=latest,
        patch_gap=0,
        has_balance_change=False,
        balance_changes=[],
    )


def evaluate_pool_matches(
    ddragon: DataDragonClient,
    matchup: MatchupRecord | None,
    pool_ids: list[str],
) -> list[PoolMatchItem]:
    """選択中ロールの持ちチャンプ一覧と対面マッチアップの相性を0トークンで突合する。"""
    if not pool_ids:
        return []

    good_ids: set[str] = set()
    bad_ids: set[str] = set()
    if matchup:
        for name in matchup.recommended_counters:
            resolved = ddragon.resolver.resolve(name)
            if resolved:
                good_ids.add(resolved)
        for name in matchup.do_not_pick:
            resolved = ddragon.resolver.resolve(name)
            if resolved:
                bad_ids.add(resolved)

    items: list[PoolMatchItem] = []
    for raw_id in pool_ids:
        cid = ddragon.resolver.resolve_or_lower(raw_id)
        summary = ddragon.get_summary(cid)
        if cid in good_ids:
            verdict = "good"
            reason = "推奨カウンターに該当（優先ピック候補）"
        elif cid in bad_ids:
            verdict = "bad"
            reason = "不利・NGピックに該当（選出注意）"
        else:
            verdict = "neutral"
            reason = "標準マッチアップ（スキルCD・ウェーブ管理次第）"
        items.append(
            PoolMatchItem(
                champion_id=summary.id,
                ddragon_id=summary.ddragon_id,
                name_ja=summary.name_ja,
                icon_url=summary.icon_url,
                verdict=verdict,
                reason=reason,
            )
        )

    order = {"good": 0, "neutral": 1, "bad": 2}
    items.sort(key=lambda item: order[item.verdict])
    return items


def _find_long_cd_skills(
    detail: ChampionDetail,
    *,
    min_cd: float = 14.0,
    include_name: bool = False,
) -> list[str]:
    """Q/W/E から序盤CDが min_cd 秒以上の重いスキルを抽出する。"""
    found: list[str] = []
    for sk in detail.skills:
        if sk.key not in ("Q", "W", "E"):
            continue
        cd1 = _extract_level1_cd(sk.cooldown)
        if cd1 is not None and cd1 >= min_cd:
            label = f"{sk.key}「{sk.name}」({sk.cooldown})" if include_name else f"{sk.key}({sk.cooldown})"
            found.append(label)
    return found


def build_head_to_head(
    my_champ: ChampionDetail,
    opponent: ChampionDetail,
) -> HeadToHeadComparison:
    """自分の持ちチャンプ vs 対面チャンプの 0トークン1v1ステータス＆スキルCD比較を作る。"""

    def _row(label: str, my_val: float, opp_val: float, suffix: str = "") -> StatComparisonRow:
        if my_val > opp_val:
            adv = "me"
        elif opp_val > my_val:
            adv = "opponent"
        else:
            adv = "even"
        fmt = lambda v: f"{v:g}{suffix}"
        return StatComparisonRow(
            label=label,
            my_value=fmt(my_val),
            opponent_value=fmt(opp_val),
            advantage=adv,
        )

    ms = my_champ.stats
    os_ = opponent.stats
    stat_rows = [
        _row("基礎HP", ms.hp, os_.hp),
        _row("物理防御", ms.armor, os_.armor),
        _row("魔法防御", ms.mr, os_.mr),
        _row("攻撃力", ms.ad, os_.ad),
        _row("射程", ms.attack_range, os_.attack_range),
        _row("移動速度", ms.move_speed, os_.move_speed),
    ]

    notes: list[str] = []
    range_diff = ms.attack_range - os_.attack_range
    if range_diff >= 150:
        notes.append(
            f"射程優位（+{range_diff:g}）: レベル1〜2から通常攻撃ハラスで体力有利を作りやすい。"
        )
    elif range_diff <= -150:
        notes.append(
            f"射程不利（{range_diff:g}）: 序盤の無駄な被弾を抑え、レベル3/6のオールインやガンク合わせを狙う。"
        )

    # 相手の長い序盤CDスキル（14秒以上）を自動抽出して狙い目として提示
    long_opp_skills = _find_long_cd_skills(opponent, include_name=True)
    if long_opp_skills:
        notes.append(
            f"{opponent.name_ja}の長い基本スキルCD: {', '.join(long_opp_skills)} → 使用直後が反撃ウィンドウ。"
        )

    my_long_skills = _find_long_cd_skills(my_champ, include_name=False)
    if my_long_skills:
        notes.append(
            f"自軍の重いCD管理: {', '.join(my_long_skills)} を空振りした直後は下がって待つ。"
        )

    return HeadToHeadComparison(
        my_champion=my_champ,
        opponent=opponent,
        stat_rows=stat_rows,
        cooldown_notes=notes,
    )


def compress_champion_context(detail: ChampionDetail) -> str:
    """AI入力トークンを最小化しつつ実数値精度を保つコンパクトなテキスト要約を生成する。"""
    s = detail.stats
    skill_parts = []
    for sk in detail.skills:
        if sk.key == "P":
            skill_parts.append(f"P:{sk.name}")
        else:
            skill_parts.append(f"{sk.key}:{sk.name}(CD:{sk.cooldown},射程:{sk.range})")
    skills_line = " / ".join(skill_parts) if skill_parts else "スキル詳細なし"
    return (
        f"{detail.name_ja}({detail.ddragon_id},Patch {detail.patch_version}) "
        f"HP:{s.hp:g} AR:{s.armor:g} MR:{s.mr:g} AD:{s.ad:g} "
        f"射程:{s.attack_range:g} MS:{s.move_speed:g} | {skills_line}"
    )
