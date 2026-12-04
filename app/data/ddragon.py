"""Riot Games Data Dragon の取得・ローカルディスクキャッシュ・パッチ差分検知（0トークン）。"""

from __future__ import annotations

import html
import json
import re
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.config import DEFAULT_FALLBACK_PATCH
from app.data.champion_resolver import BUILTIN_PROPER_IDS, ChampionResolver
from app.models import (
    ChampionDetail,
    ChampionStats,
    ChampionSummary,
    PatchCheckResponse,
    PatchDiffItem,
    SkillInfo,
)

VERSIONS_URL = "https://ddragon.leagueoflegends.com/api/versions.json"
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_SPELL_KEYS = ("Q", "W", "E", "R")


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _clean_html(text: str) -> str:
    """Data Dragon のスキル説明に含まれるHTMLタグをプレーンテキストへ整形する。"""
    if not text:
        return ""
    replaced = re.sub(r"<br\s*/?>", " / ", text, flags=re.IGNORECASE)
    stripped = _HTML_TAG_RE.sub("", replaced)
    unescaped = html.unescape(stripped)
    return _WHITESPACE_RE.sub(" ", unescaped).strip()


def _default_fetch_json(url: str, timeout: float = 6.0) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "LoL-Counter-Coach/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_patch_tuple(version: str | None) -> tuple[int, int] | None:
    """'16.19.1' のようなパッチ文字列から (major, minor) を抽出する。"""
    if not version:
        return None
    parts = version.strip().split(".")
    if len(parts) < 2:
        return None
    try:
        return int(parts[0]), int(parts[1])
    except ValueError:
        return None


def compute_patch_gap(record_patch: str | None, latest_patch: str) -> int | None:
    """レコードのパッチと最新パッチの差（パッチ数）を概算する。"""
    rec = parse_patch_tuple(record_patch)
    lat = parse_patch_tuple(latest_patch)
    if rec is None or lat is None:
        return None
    if rec[0] == lat[0]:
        return max(0, lat[1] - rec[1])
    # シーズン（メジャー）を跨ぐ場合は大きめの差として扱う（約24パッチ/年）
    return max(1, (lat[0] - rec[0]) * 24 + (lat[1] - rec[1]))


class DataDragonClient:
    """Data Dragon のローカルキャッシュ管理・パッチ鮮度確認・スキル差分検知クライアント。"""

    def __init__(
        self,
        cache_dir: Path,
        ttl_hours: int = 12,
        timeout_sec: float = 6.0,
        fetcher: Callable[[str], Any] | None = None,
    ) -> None:
        self.cache_dir = cache_dir
        self.ttl_hours = ttl_hours
        self.timeout_sec = timeout_sec
        self._fetcher = fetcher or (lambda url: _default_fetch_json(url, self.timeout_sec))
        self.resolver = ChampionResolver()
        self._meta_path = self.cache_dir / "meta.json"
        self._champions_cache: dict[str, dict] = {}
        self._meta: dict[str, Any] = self._load_meta()
        self._hydrate_local_champions()

    def _load_meta(self) -> dict[str, Any]:
        if self._meta_path.exists():
            try:
                return json.loads(self._meta_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {
            "latest_patch": DEFAULT_FALLBACK_PATCH,
            "previous_patch": None,
            "last_checked_at": None,
        }

    def _save_meta(self) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._meta_path.write_text(
            json.dumps(self._meta, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _champions_list_path(self, patch: str) -> Path:
        return self.cache_dir / patch / "champions_ja.json"

    def _champion_detail_path(self, patch: str, ddragon_id: str) -> Path:
        return self.cache_dir / patch / "detail" / f"{ddragon_id}.json"

    def _hydrate_local_champions(self) -> None:
        """起動時に既存のローカルキャッシュがあれば即座にメモリとResolverへ読み込む。"""
        patch = self._meta.get("latest_patch", DEFAULT_FALLBACK_PATCH)
        path = self._champions_list_path(patch)
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data:
                    self._champions_cache = data
                    self.resolver.update_from_ddragon(data)
            except Exception:
                pass

    def _is_patch_check_expired(self) -> bool:
        last = self._meta.get("last_checked_at")
        if not last:
            return True
        try:
            checked_dt = datetime.fromisoformat(last)
            return datetime.now(UTC) - checked_dt >= timedelta(hours=self.ttl_hours)
        except ValueError:
            return True

    @property
    def latest_patch(self) -> str:
        return str(self._meta.get("latest_patch") or DEFAULT_FALLBACK_PATCH)

    @property
    def previous_patch(self) -> str | None:
        prev = self._meta.get("previous_patch")
        return str(prev) if prev else None

    @property
    def last_checked_at(self) -> str | None:
        val = self._meta.get("last_checked_at")
        return str(val) if val else None

    def check_patch(self, force: bool = False) -> PatchCheckResponse:
        """最新パッチを確認し、更新があれば新パッチのチャンピオン一覧をキャッシュする。"""
        current = self.latest_patch
        updated = False

        if force or self._is_patch_check_expired():
            try:
                versions = self._fetcher(VERSIONS_URL)
                if isinstance(versions, list) and versions:
                    fetched_patch = str(versions[0])
                    if fetched_patch != current:
                        if self._champions_list_path(current).exists():
                            self._meta["previous_patch"] = current
                        self._meta["latest_patch"] = fetched_patch
                        updated = True
                    self._meta["last_checked_at"] = _utc_now_iso()
                    self._save_meta()
            except Exception:
                # オフライン時は既存キャッシュで動作を継続
                pass

        self._ensure_champions_loaded(force=updated)

        return PatchCheckResponse(
            latest_patch=self.latest_patch,
            previous_patch=self.previous_patch,
            updated=updated,
            checked_at=self.last_checked_at or _utc_now_iso(),
            champion_count=len(self._champions_cache),
        )

    def _ensure_champions_loaded(self, force: bool = False) -> dict[str, dict]:
        patch = self.latest_patch
        path = self._champions_list_path(patch)

        if not force and self._champions_cache and path.exists():
            return self._champions_cache

        if not force and path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data:
                    self._champions_cache = data
                    self.resolver.update_from_ddragon(data)
                    return self._champions_cache
            except Exception:
                pass

        try:
            url = f"https://ddragon.leagueoflegends.com/cdn/{patch}/data/ja_JP/champion.json"
            payload = self._fetcher(url)
            data = payload.get("data", {}) if isinstance(payload, dict) else {}
            if isinstance(data, dict) and data:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                self._champions_cache = data
                self.resolver.update_from_ddragon(data)
                return self._champions_cache
        except Exception:
            pass

        return self._champions_cache

    def icon_url(self, ddragon_id: str, patch: str | None = None) -> str:
        ver = patch or self.latest_patch
        return f"https://ddragon.leagueoflegends.com/cdn/{ver}/img/champion/{ddragon_id}.png"

    def splash_url(self, ddragon_id: str) -> str:
        return f"https://ddragon.leagueoflegends.com/cdn/img/champion/splash/{ddragon_id}_0.jpg"

    def list_champions(self) -> list[ChampionSummary]:
        """全チャンピオンの一覧を返す（ローカルキャッシュ優先）。"""
        self.check_patch(force=False)
        patch = self.latest_patch
        data = self._ensure_champions_loaded()

        items: list[ChampionSummary] = []
        if data:
            for ddragon_id, info in data.items():
                items.append(
                    ChampionSummary(
                        id=ddragon_id.lower(),
                        ddragon_id=ddragon_id,
                        name_ja=str(info.get("name", ddragon_id)),
                        title_ja=str(info.get("title", "")),
                        icon_url=self.icon_url(ddragon_id, patch),
                        splash_url=self.splash_url(ddragon_id),
                    )
                )
        else:
            # 完全オフライン＋キャッシュ空時の最低限フォールバック
            known_ids = sorted(set(BUILTIN_PROPER_IDS.keys()) | set(self.resolver._id_to_proper.keys()))
            for cid in known_ids:
                proper = self.resolver.proper_id(cid)
                items.append(
                    ChampionSummary(
                        id=cid,
                        ddragon_id=proper,
                        name_ja=self.resolver.ja_name(cid),
                        title_ja="",
                        icon_url=self.icon_url(proper, patch),
                        splash_url=self.splash_url(proper),
                    )
                )

        items.sort(key=lambda c: c.name_ja)
        return items

    def get_summary(self, champion_id: str) -> ChampionSummary:
        """champion_id（小文字）から軽量サマリを返す。"""
        cid = champion_id.strip().lower()
        proper = self.resolver.proper_id(cid)
        patch = self.latest_patch
        info = self._champions_cache.get(proper, {})
        return ChampionSummary(
            id=cid,
            ddragon_id=proper,
            name_ja=str(info.get("name") or self.resolver.ja_name(cid)),
            title_ja=str(info.get("title", "")),
            icon_url=self.icon_url(proper, patch),
            splash_url=self.splash_url(proper),
        )

    def _load_or_fetch_detail_raw(
        self, ddragon_id: str, patch: str, allow_network: bool = True
    ) -> dict[str, Any] | None:
        path = self._champion_detail_path(patch, ddragon_id)
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                pass

        if not allow_network:
            return None

        try:
            url = (
                f"https://ddragon.leagueoflegends.com/cdn/{patch}/data/ja_JP/"
                f"champion/{ddragon_id}.json"
            )
            payload = self._fetcher(url)
            champ_data = (
                payload.get("data", {}).get(ddragon_id)
                if isinstance(payload, dict)
                else None
            )
            if isinstance(champ_data, dict):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(
                    json.dumps(champ_data, ensure_ascii=False), encoding="utf-8"
                )
                return champ_data
        except Exception:
            pass
        return None

    def get_champion_detail(self, raw_query: str) -> ChampionDetail | None:
        """任意のチャンピオン表記から詳細情報（基礎ステ＋Q/W/E/Rスキル）を取得する。"""
        self.check_patch(force=False)
        self._ensure_champions_loaded()

        cid = self.resolver.resolve(raw_query)
        if not cid:
            return None

        proper = self.resolver.proper_id(cid)
        patch = self.latest_patch
        raw = self._load_or_fetch_detail_raw(proper, patch, allow_network=True)

        if raw is None:
            # 詳細取得に失敗しても一覧キャッシュまたは基本情報で返す
            summary = self.get_summary(cid)
            list_info = self._champions_cache.get(proper, {})
            stats_raw = list_info.get("stats", {})
            return ChampionDetail(
                **summary.model_dump(),
                patch_version=patch,
                resource=str(list_info.get("partype") or "マナ"),
                stats=self._parse_stats(stats_raw),
                skills=[],
            )

        skills = self._parse_skills(raw)
        return ChampionDetail(
            id=cid,
            ddragon_id=proper,
            name_ja=str(raw.get("name") or self.resolver.ja_name(cid)),
            title_ja=str(raw.get("title", "")),
            icon_url=self.icon_url(proper, patch),
            splash_url=self.splash_url(proper),
            patch_version=patch,
            resource=str(raw.get("partype") or "マナ"),
            stats=self._parse_stats(raw.get("stats", {})),
            skills=skills,
        )

    @staticmethod
    def _parse_stats(stats_raw: dict[str, Any]) -> ChampionStats:
        return ChampionStats(
            hp=float(stats_raw.get("hp", 0) or 0),
            hp_per_level=float(stats_raw.get("hpperlevel", 0) or 0),
            armor=float(stats_raw.get("armor", 0) or 0),
            armor_per_level=float(stats_raw.get("armorperlevel", 0) or 0),
            mr=float(stats_raw.get("spellblock", 0) or 0),
            mr_per_level=float(stats_raw.get("spellblockperlevel", 0) or 0),
            ad=float(stats_raw.get("attackdamage", 0) or 0),
            ad_per_level=float(stats_raw.get("attackdamageperlevel", 0) or 0),
            attack_range=float(stats_raw.get("attackrange", 0) or 0),
            move_speed=float(stats_raw.get("movespeed", 0) or 0),
        )

    @staticmethod
    def _parse_skills(raw: dict[str, Any]) -> list[SkillInfo]:
        skills: list[SkillInfo] = []
        passive = raw.get("passive")
        if isinstance(passive, dict):
            skills.append(
                SkillInfo(
                    key="P",
                    name=str(passive.get("name", "パッシブ")),
                    cooldown="-",
                    cost="-",
                    range="-",
                    description=_clean_html(str(passive.get("description", "")))[:180],
                )
            )

        spells = raw.get("spells") or []
        for idx, spell in enumerate(spells[:4]):
            if not isinstance(spell, dict):
                continue
            key = _SPELL_KEYS[idx]
            cd_burn = str(spell.get("cooldownBurn", "-"))
            cost_burn = str(spell.get("costBurn", "-"))
            range_burn = str(spell.get("rangeBurn", "-"))
            desc = _clean_html(str(spell.get("description", "")))[:180]
            skills.append(
                SkillInfo(
                    key=key,
                    name=str(spell.get("name", key)),
                    cooldown=f"{cd_burn}s" if cd_burn not in ("", "-", "0") else "-",
                    cost=cost_burn if cost_burn not in ("", "0") else "なし",
                    range=range_burn if range_burn not in ("", "0") else "-",
                    description=desc,
                )
            )
        return skills

    def compute_patch_diff(
        self,
        ddragon_id: str,
        from_patch: str | None = None,
        to_patch: str | None = None,
    ) -> list[PatchDiffItem]:
        """旧パッチキャッシュと現パッチキャッシュのステータス・スキルCD差分を0トークンで検出する。"""
        target_patch = to_patch or self.latest_patch
        base_patch = from_patch or self.previous_patch
        if not base_patch or base_patch == target_patch:
            return []

        old_raw = self._load_or_fetch_detail_raw(ddragon_id, base_patch, allow_network=False)
        new_raw = self._load_or_fetch_detail_raw(ddragon_id, target_patch, allow_network=False)
        if not old_raw or not new_raw:
            return []

        diffs: list[PatchDiffItem] = []
        stat_fields = [
            ("hp", "基礎HP"),
            ("armor", "基礎物理防御"),
            ("spellblock", "基礎魔法防御"),
            ("attackdamage", "基礎攻撃力"),
            ("attackrange", "射程"),
            ("movespeed", "移動速度"),
        ]
        old_stats = old_raw.get("stats", {})
        new_stats = new_raw.get("stats", {})
        for key, label in stat_fields:
            v_old = old_stats.get(key)
            v_new = new_stats.get(key)
            if v_old != v_new and v_old is not None and v_new is not None:
                diffs.append(PatchDiffItem(field=label, before=str(v_old), after=str(v_new)))

        old_spells = old_raw.get("spells") or []
        new_spells = new_raw.get("spells") or []
        for idx, key_label in enumerate(_SPELL_KEYS):
            if idx >= len(old_spells) or idx >= len(new_spells):
                continue
            o_sp = old_spells[idx]
            n_sp = new_spells[idx]
            if o_sp.get("cooldownBurn") != n_sp.get("cooldownBurn"):
                diffs.append(
                    PatchDiffItem(
                        field=f"{key_label} CD",
                        before=f"{o_sp.get('cooldownBurn')}s",
                        after=f"{n_sp.get('cooldownBurn')}s",
                    )
                )
            if o_sp.get("costBurn") != n_sp.get("costBurn"):
                diffs.append(
                    PatchDiffItem(
                        field=f"{key_label} コスト",
                        before=str(o_sp.get("costBurn")),
                        after=str(n_sp.get("costBurn")),
                    )
                )
        return diffs
