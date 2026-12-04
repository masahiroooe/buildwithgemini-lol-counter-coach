"""SQLite によるローカル永続化層（マッチアップDB・ロール別プール・AIキャッシュ・トークン集計）。"""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.config import ROLES
from app.data.seed_matchups import (
    DEFAULT_ROLE_OPPONENTS,
    DEFAULT_ROLE_POOLS,
    SEED_MATCHUPS,
)
from app.models import (
    MAX_BANS_PER_SIDE,
    MAX_TEAM_PRESETS,
    MAX_TEAM_ROLE_POOL,
    ApiKeyItem,
    ApiKeyListResponse,
    MatchupRecord,
    TeamDraft,
    TeamDraftUpdate,
    TeamPreset,
    TeamPresetUpsert,
    TokenUsageSummary,
    UiSettings,
    UserProfile,
    UserProfileUpdate,
)
from app.utils import is_expired, mask_secret, to_json_str, utc_now_iso, utc_today_prefix

# 後方互換エイリアス
mask_api_key = mask_secret


class LocalStore:
    """単一SQLiteファイルでアプリの全ローカルデータを永続化するストア。"""

    def __init__(self, db_path: Path, ai_cache_ttl_days: int = 14) -> None:
        self.db_path = db_path
        self.ai_cache_ttl_days = ai_cache_ttl_days
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS matchups (
                    champion_id TEXT PRIMARY KEY,
                    champion_name TEXT NOT NULL,
                    lane TEXT NOT NULL,
                    recommended_counters TEXT NOT NULL,
                    counter_reasons TEXT NOT NULL,
                    do_not_pick TEXT NOT NULL,
                    do_not_pick_reasons TEXT NOT NULL,
                    playstyle_tips TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'seed',
                    patch_version TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS user_profile (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    active_role TEXT NOT NULL DEFAULT 'MID',
                    role_pools TEXT NOT NULL,
                    role_opponents TEXT NOT NULL,
                    ui_settings TEXT NOT NULL DEFAULT '{}',
                    rank_tier TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS ai_cache (
                    cache_key TEXT PRIMARY KEY,
                    response_json TEXT NOT NULL,
                    patch_version TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS token_usage (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    purpose TEXT NOT NULL,
                    model TEXT NOT NULL,
                    prompt_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    total_tokens INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS api_keys (
                    id TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    api_key TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS app_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS team_draft (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    my_role TEXT NOT NULL DEFAULT 'MID',
                    ally_side TEXT NOT NULL DEFAULT 'blue',
                    ally_team_id TEXT,
                    enemy_team_id TEXT,
                    ally_json TEXT NOT NULL,
                    enemy_json TEXT NOT NULL,
                    ally_bans_json TEXT NOT NULL DEFAULT '[]',
                    enemy_bans_json TEXT NOT NULL DEFAULT '[]',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS team_presets (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    role_pools TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            self._migrate_schema(conn)
            self._seed_defaults(conn)
        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass

    @staticmethod
    def _migrate_schema(conn: sqlite3.Connection) -> None:
        """既存のSQLite DBに新カラムが不足している場合は安全に追加する。"""
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(user_profile)").fetchall()
        }
        if "ui_settings" not in cols:
            conn.execute(
                "ALTER TABLE user_profile ADD COLUMN ui_settings TEXT NOT NULL DEFAULT '{}'"
            )

        draft_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(team_draft)").fetchall()
        }
        if "ally_side" not in draft_cols:
            conn.execute(
                "ALTER TABLE team_draft ADD COLUMN ally_side TEXT NOT NULL DEFAULT 'blue'"
            )
        if "ally_team_id" not in draft_cols:
            conn.execute("ALTER TABLE team_draft ADD COLUMN ally_team_id TEXT")
        if "enemy_team_id" not in draft_cols:
            conn.execute("ALTER TABLE team_draft ADD COLUMN enemy_team_id TEXT")
        if "ally_bans_json" not in draft_cols:
            conn.execute(
                "ALTER TABLE team_draft ADD COLUMN ally_bans_json TEXT NOT NULL DEFAULT '[]'"
            )
        if "enemy_bans_json" not in draft_cols:
            conn.execute(
                "ALTER TABLE team_draft ADD COLUMN enemy_bans_json TEXT NOT NULL DEFAULT '[]'"
            )

    def _seed_defaults(self, conn: sqlite3.Connection) -> None:
        now = utc_now_iso()
        count_row = conn.execute("SELECT COUNT(*) AS cnt FROM matchups").fetchone()
        if count_row and count_row["cnt"] == 0:
            for item in SEED_MATCHUPS:
                conn.execute(
                    """
                    INSERT INTO matchups (
                        champion_id, champion_name, lane,
                        recommended_counters, counter_reasons,
                        do_not_pick, do_not_pick_reasons,
                        playstyle_tips, source, patch_version, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item["champion_id"],
                        item["champion_name"],
                        item["lane"],
                        to_json_str(item["recommended_counters"]),
                        item["counter_reasons"],
                        to_json_str(item["do_not_pick"]),
                        item["do_not_pick_reasons"],
                        item["playstyle_tips"],
                        item.get("source", "seed"),
                        item.get("patch_version", ""),
                        now,
                    ),
                )

        prof_row = conn.execute("SELECT id FROM user_profile WHERE id = 1").fetchone()
        if prof_row is None:
            conn.execute(
                """
                INSERT INTO user_profile (
                    id, active_role, role_pools, role_opponents, ui_settings,
                    rank_tier, notes, updated_at
                ) VALUES (1, ?, ?, ?, ?, '', '', ?)
                """,
                (
                    "MID",
                    to_json_str(DEFAULT_ROLE_POOLS),
                    to_json_str(DEFAULT_ROLE_OPPONENTS),
                    to_json_str(UiSettings().model_dump()),
                    now,
                ),
            )

        draft_row = conn.execute("SELECT id FROM team_draft WHERE id = 1").fetchone()
        if draft_row is None:
            empty_side = {role: None for role in ROLES}
            conn.execute(
                """
                INSERT INTO team_draft (
                    id, my_role, ally_side, ally_team_id, enemy_team_id,
                    ally_json, enemy_json, ally_bans_json, enemy_bans_json, updated_at
                )
                VALUES (1, 'MID', 'blue', NULL, NULL, ?, ?, '[]', '[]', ?)
                """,
                (to_json_str(empty_side), to_json_str(empty_side), now),
            )

    # --- Matchups CRUD ---

    @staticmethod
    def _row_to_matchup(row: sqlite3.Row) -> MatchupRecord:
        return MatchupRecord(
            champion_id=row["champion_id"],
            champion_name=row["champion_name"],
            lane=row["lane"],
            recommended_counters=json.loads(row["recommended_counters"]),
            counter_reasons=row["counter_reasons"],
            do_not_pick=json.loads(row["do_not_pick"]),
            do_not_pick_reasons=row["do_not_pick_reasons"],
            playstyle_tips=row["playstyle_tips"],
            source=row["source"],
            patch_version=row["patch_version"],
            updated_at=row["updated_at"],
        )

    def get_matchup(self, champion_id: str) -> MatchupRecord | None:
        cid = champion_id.strip().lower()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM matchups WHERE champion_id = ?", (cid,)
            ).fetchone()
        return self._row_to_matchup(row) if row else None

    def list_matchups(self) -> list[MatchupRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM matchups ORDER BY champion_id ASC"
            ).fetchall()
        return [self._row_to_matchup(r) for r in rows]

    def upsert_matchup(self, record: MatchupRecord) -> MatchupRecord:
        now = record.updated_at or utc_now_iso()
        saved = record.model_copy(
            update={"champion_id": record.champion_id.strip().lower(), "updated_at": now}
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO matchups (
                    champion_id, champion_name, lane,
                    recommended_counters, counter_reasons,
                    do_not_pick, do_not_pick_reasons,
                    playstyle_tips, source, patch_version, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(champion_id) DO UPDATE SET
                    champion_name = excluded.champion_name,
                    lane = excluded.lane,
                    recommended_counters = excluded.recommended_counters,
                    counter_reasons = excluded.counter_reasons,
                    do_not_pick = excluded.do_not_pick,
                    do_not_pick_reasons = excluded.do_not_pick_reasons,
                    playstyle_tips = excluded.playstyle_tips,
                    source = excluded.source,
                    patch_version = excluded.patch_version,
                    updated_at = excluded.updated_at
                """,
                (
                    saved.champion_id,
                    saved.champion_name,
                    saved.lane,
                    to_json_str(saved.recommended_counters),
                    saved.counter_reasons,
                    to_json_str(saved.do_not_pick),
                    saved.do_not_pick_reasons,
                    saved.playstyle_tips,
                    saved.source,
                    saved.patch_version,
                    saved.updated_at,
                ),
            )
        return saved

    # --- User Profile (ロール別ピックプール・定番対面) ---

    @staticmethod
    def _normalize_role_map(
        raw: dict[str, list[str]], fallback: dict[str, list[str]]
    ) -> dict[str, list[str]]:
        result: dict[str, list[str]] = {}
        for role in ROLES:
            source_list = raw.get(role, fallback.get(role, []))
            deduped: list[str] = []
            for cid in source_list:
                norm = str(cid).strip().lower()
                if norm and norm not in deduped:
                    deduped.append(norm)
            result[role] = deduped
        return result

    def get_profile(self) -> UserProfile:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM user_profile WHERE id = 1"
            ).fetchone()
        if row is None:
            return UserProfile(
                active_role="MID",
                role_pools=dict(DEFAULT_ROLE_POOLS),
                role_opponents=dict(DEFAULT_ROLE_OPPONENTS),
                updated_at=utc_now_iso(),
            )
        role_pools = self._normalize_role_map(
            json.loads(row["role_pools"]), DEFAULT_ROLE_POOLS
        )
        role_opponents = self._normalize_role_map(
            json.loads(row["role_opponents"]), DEFAULT_ROLE_OPPONENTS
        )
        raw_ui = row["ui_settings"] if "ui_settings" in row.keys() else "{}"
        try:
            ui_settings = UiSettings.model_validate(json.loads(raw_ui or "{}"))
        except Exception:
            ui_settings = UiSettings()
        active = row["active_role"] if row["active_role"] in ROLES else "MID"
        return UserProfile(
            active_role=active,
            role_pools=role_pools,
            role_opponents=role_opponents,
            ui_settings=ui_settings,
            rank_tier=row["rank_tier"],
            notes=row["notes"],
            updated_at=row["updated_at"],
        )

    def update_profile(self, update: UserProfileUpdate) -> UserProfile:
        current = self.get_profile()
        active_role = update.active_role or current.active_role
        role_pools = (
            self._normalize_role_map(update.role_pools, current.role_pools)
            if update.role_pools is not None
            else current.role_pools
        )
        role_opponents = (
            self._normalize_role_map(update.role_opponents, current.role_opponents)
            if update.role_opponents is not None
            else current.role_opponents
        )
        ui_settings = update.ui_settings if update.ui_settings is not None else current.ui_settings
        rank_tier = update.rank_tier if update.rank_tier is not None else current.rank_tier
        notes = update.notes if update.notes is not None else current.notes
        now = utc_now_iso()

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE user_profile
                SET active_role = ?, role_pools = ?, role_opponents = ?, ui_settings = ?,
                    rank_tier = ?, notes = ?, updated_at = ?
                WHERE id = 1
                """,
                (
                    active_role,
                    to_json_str(role_pools),
                    to_json_str(role_opponents),
                    to_json_str(ui_settings.model_dump()),
                    rank_tier,
                    notes,
                    now,
                ),
            )
        return self.get_profile()

    # --- AI Cache (パッチ連動 + TTL失効) ---

    def get_ai_cache(self, cache_key: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT response_json, created_at FROM ai_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            if not row:
                return None
            if is_expired(row["created_at"], timedelta(days=self.ai_cache_ttl_days)):
                conn.execute("DELETE FROM ai_cache WHERE cache_key = ?", (cache_key,))
                return None
            try:
                return json.loads(row["response_json"])
            except Exception:
                return None

    def set_ai_cache(
        self,
        cache_key: str,
        payload: dict[str, Any],
        patch_version: str,
        created_at: str | None = None,
    ) -> None:
        now = created_at or utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO ai_cache (cache_key, response_json, patch_version, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    response_json = excluded.response_json,
                    patch_version = excluded.patch_version,
                    created_at = excluded.created_at
                """,
                (cache_key, to_json_str(payload), patch_version, now),
            )

    def purge_expired_cache(self) -> int:
        cutoff = (datetime.now(UTC) - timedelta(days=self.ai_cache_ttl_days)).isoformat()
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM ai_cache WHERE created_at < ?", (cutoff,))
            return cur.rowcount

    def _count_rows(self, table: str) -> int:
        with self._connect() as conn:
            row = conn.execute(f"SELECT COUNT(*) AS cnt FROM {table}").fetchone()
            return int(row["cnt"]) if row else 0

    def count_ai_cache(self) -> int:
        return self._count_rows("ai_cache")

    def clear_all_ai_cache(self) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM ai_cache")
            return cur.rowcount

    def count_matchups(self) -> int:
        return self._count_rows("matchups")

    # --- Token Usage Log ---

    def record_token_usage(
        self,
        purpose: str,
        model: str,
        prompt_tokens: int,
        output_tokens: int,
        total_tokens: int,
    ) -> None:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO token_usage (
                    purpose, model, prompt_tokens, output_tokens, total_tokens, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (purpose, model, prompt_tokens, output_tokens, total_tokens, now),
            )

    def get_token_usage_summary(self) -> TokenUsageSummary:
        today_prefix = f"{utc_today_prefix()}%"
        with self._connect() as conn:
            total_row = conn.execute(
                "SELECT COUNT(*) AS calls, COALESCE(SUM(total_tokens), 0) AS tokens FROM token_usage"
            ).fetchone()
            today_row = conn.execute(
                """
                SELECT COUNT(*) AS calls, COALESCE(SUM(total_tokens), 0) AS tokens
                FROM token_usage WHERE created_at LIKE ?
                """,
                (today_prefix,),
            ).fetchone()
            purpose_rows = conn.execute(
                """
                SELECT purpose, COALESCE(SUM(total_tokens), 0) AS tokens
                FROM token_usage GROUP BY purpose
                """
            ).fetchall()

        return TokenUsageSummary(
            today_calls=int(today_row["calls"]) if today_row else 0,
            today_tokens=int(today_row["tokens"]) if today_row else 0,
            total_calls=int(total_row["calls"]) if total_row else 0,
            total_tokens=int(total_row["tokens"]) if total_row else 0,
            by_purpose={r["purpose"]: int(r["tokens"]) for r in purpose_rows},
        )

    # --- API Keys (トークンの登録・切替・削除・解除) ---

    def _get_meta(self, conn: sqlite3.Connection, key: str, default: str = "") -> str:
        row = conn.execute("SELECT value FROM app_meta WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row else default

    def _set_meta(self, conn: sqlite3.Connection, key: str, value: str) -> None:
        conn.execute(
            """
            INSERT INTO app_meta (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )

    def resolve_active_api_key(
        self, env_key: str | None = None
    ) -> tuple[str | None, str, str, str | None]:
        """現在有効な (生APIキー, source='saved'|'env'|'none', ラベル, key_id) を返す。"""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, label, api_key FROM api_keys WHERE is_active = 1 LIMIT 1"
            ).fetchone()
            if row:
                return str(row["api_key"]), "saved", str(row["label"]), str(row["id"])

            key_mode = self._get_meta(conn, "api_key_mode", "env")
            if key_mode != "none" and env_key and env_key.strip():
                return env_key.strip(), "env", "環境変数 (.env)", None

        return None, "none", "未設定", None

    def list_api_keys(self, env_key: str | None = None) -> ApiKeyListResponse:
        """マスク済みのAPIキー一覧と現在の有効状態を返す。"""
        active_raw, source, active_label, active_id = self.resolve_active_api_key(env_key)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, label, api_key, is_active, created_at FROM api_keys ORDER BY created_at DESC"
            ).fetchall()

        items = [
            ApiKeyItem(
                id=str(r["id"]),
                label=str(r["label"]),
                masked_key=mask_api_key(str(r["api_key"])),
                is_active=bool(r["is_active"]),
                created_at=str(r["created_at"]),
            )
            for r in rows
        ]
        env_clean = (env_key or "").strip()
        return ApiKeyListResponse(
            active_source=source,  # type: ignore[arg-type]
            active_key_id=active_id,
            active_label=active_label,
            active_masked=mask_api_key(active_raw),
            env_key_available=bool(env_clean),
            env_key_masked=mask_api_key(env_clean),
            items=items,
        )

    def add_api_key(
        self,
        *,
        label: str,
        api_key: str,
        activate: bool = True,
        env_key: str | None = None,
    ) -> ApiKeyListResponse:
        clean_label = label.strip()
        clean_key = api_key.strip()
        if not clean_label or not clean_key:
            raise ValueError("ラベルとAPIキーを入力してください。")

        key_id = uuid.uuid4().hex[:12]
        now = utc_now_iso()
        with self._connect() as conn:
            if activate:
                conn.execute("UPDATE api_keys SET is_active = 0")
                self._set_meta(conn, "api_key_mode", "saved")
            conn.execute(
                """
                INSERT INTO api_keys (id, label, api_key, is_active, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (key_id, clean_label, clean_key, 1 if activate else 0, now, now),
            )
        return self.list_api_keys(env_key=env_key)

    def activate_api_key(
        self, key_id: str, *, env_key: str | None = None
    ) -> ApiKeyListResponse | None:
        now = utc_now_iso()
        with self._connect() as conn:
            exists = conn.execute(
                "SELECT id FROM api_keys WHERE id = ?", (key_id,)
            ).fetchone()
            if not exists:
                return None
            conn.execute("UPDATE api_keys SET is_active = 0")
            conn.execute(
                "UPDATE api_keys SET is_active = 1, updated_at = ? WHERE id = ?",
                (now, key_id),
            )
            self._set_meta(conn, "api_key_mode", "saved")
        return self.list_api_keys(env_key=env_key)

    def set_api_key_mode(
        self, mode: str, *, env_key: str | None = None
    ) -> ApiKeyListResponse:
        with self._connect() as conn:
            conn.execute("UPDATE api_keys SET is_active = 0")
            self._set_meta(conn, "api_key_mode", "none" if mode == "none" else "env")
        return self.list_api_keys(env_key=env_key)

    def delete_api_key(
        self, key_id: str, *, env_key: str | None = None
    ) -> ApiKeyListResponse | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT is_active FROM api_keys WHERE id = ?", (key_id,)
            ).fetchone()
            if not row:
                return None
            was_active = bool(row["is_active"])
            conn.execute("DELETE FROM api_keys WHERE id = ?", (key_id,))
            if was_active:
                # 削除したのがアクティブキーだった場合、他キーがあれば勝手に切り替えずモードを戻す
                self._set_meta(conn, "api_key_mode", "env" if (env_key or "").strip() else "none")
        return self.list_api_keys(env_key=env_key)

    # --- Team Presets (最大10チームのロール別得意プール登録) ---

    @staticmethod
    def _normalize_team_pools(raw: dict[str, list[str]] | None) -> dict[str, list[str]]:
        normalized: dict[str, list[str]] = {role: [] for role in ROLES}
        if not raw:
            return normalized
        for role in ROLES:
            seen: set[str] = set()
            clean: list[str] = []
            for item in raw.get(role, []):
                val = str(item or "").strip().lower()
                if val and val not in seen:
                    seen.add(val)
                    clean.append(val)
                    if len(clean) >= MAX_TEAM_ROLE_POOL:
                        break
            normalized[role] = clean
        return normalized

    def _row_to_team_preset(self, row: sqlite3.Row) -> TeamPreset:
        return TeamPreset(
            id=row["id"],
            name=row["name"],
            role_pools=self._normalize_team_pools(json.loads(row["role_pools"])),
            notes=row["notes"],
            updated_at=row["updated_at"],
        )

    def list_team_presets(self) -> list[TeamPreset]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM team_presets ORDER BY created_at ASC, id ASC"
            ).fetchall()
        return [self._row_to_team_preset(r) for r in rows]

    def get_team_preset(self, team_id: str) -> TeamPreset | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM team_presets WHERE id = ?", (team_id,)
            ).fetchone()
        return self._row_to_team_preset(row) if row else None

    def create_team_preset(self, payload: TeamPresetUpsert) -> TeamPreset:
        name = payload.name.strip()
        if not name:
            raise ValueError("チーム名を入力してください。")
        pools = self._normalize_team_pools(payload.role_pools)
        now = utc_now_iso()
        team_id = f"team_{uuid.uuid4().hex[:10]}"
        with self._connect() as conn:
            cnt = conn.execute("SELECT COUNT(*) AS cnt FROM team_presets").fetchone()["cnt"]
            if int(cnt) >= MAX_TEAM_PRESETS:
                raise ValueError(f"チーム登録は最大 {MAX_TEAM_PRESETS} チームまでです。")
            conn.execute(
                """
                INSERT INTO team_presets (id, name, role_pools, notes, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (team_id, name, to_json_str(pools), payload.notes.strip(), now, now),
            )
        return self.get_team_preset(team_id)  # type: ignore[return-value]

    def update_team_preset(self, team_id: str, payload: TeamPresetUpsert) -> TeamPreset | None:
        name = payload.name.strip()
        if not name:
            raise ValueError("チーム名を入力してください。")
        pools = self._normalize_team_pools(payload.role_pools)
        now = utc_now_iso()
        with self._connect() as conn:
            exists = conn.execute(
                "SELECT id FROM team_presets WHERE id = ?", (team_id,)
            ).fetchone()
            if not exists:
                return None
            conn.execute(
                """
                UPDATE team_presets
                SET name = ?, role_pools = ?, notes = ?, updated_at = ?
                WHERE id = ?
                """,
                (name, to_json_str(pools), payload.notes.strip(), now, team_id),
            )
        return self.get_team_preset(team_id)

    def delete_team_preset(self, team_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM team_presets WHERE id = ?", (team_id,))
            if cur.rowcount == 0:
                return False
            # 削除したチームが現在のドラフトに紐づいていた場合は解除する
            conn.execute(
                "UPDATE team_draft SET ally_team_id = NULL WHERE ally_team_id = ?",
                (team_id,),
            )
            conn.execute(
                "UPDATE team_draft SET enemy_team_id = NULL WHERE enemy_team_id = ?",
                (team_id,),
            )
        return True

    def upsert_team_slot(self, slot_number: int, role_pools: dict[str, list[str]]) -> TeamPreset:
        """番号 1〜10 固定ID（slot_1..slot_10）でチーム編成を保存（Upsert）する。"""
        if not (1 <= slot_number <= MAX_TEAM_PRESETS):
            raise ValueError(f"チーム番号は 1〜{MAX_TEAM_PRESETS} の範囲で指定してください。")
        team_id = f"slot_{slot_number}"
        name = f"チーム{slot_number}"
        pools = self._normalize_team_pools(role_pools)
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO team_presets (id, name, role_pools, notes, created_at, updated_at)
                VALUES (?, ?, ?, '', ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    role_pools = excluded.role_pools,
                    updated_at = excluded.updated_at
                """,
                (team_id, name, to_json_str(pools), now, now),
            )
        return self.get_team_preset(team_id)  # type: ignore[return-value]

    # --- Team Draft (5v5 チーム編成・BAN・サイドの永続化) ---

    @staticmethod
    def _normalize_draft_side(
        raw: dict[str, str | None] | None,
        base: dict[str, str | None] | None = None,
    ) -> dict[str, str | None]:
        result: dict[str, str | None] = {role: None for role in ROLES}
        if base:
            for role in ROLES:
                val = base.get(role)
                result[role] = str(val).strip().lower() if val and str(val).strip() else None
        if raw:
            for role in ROLES:
                if role in raw:
                    val = raw[role]
                    result[role] = str(val).strip().lower() if val and str(val).strip() else None
        return result

    @staticmethod
    def _normalize_bans(raw: list[str] | None) -> list[str]:
        if not raw:
            return []
        seen: set[str] = set()
        clean: list[str] = []
        for item in raw:
            val = str(item or "").strip().lower()
            if val and val not in seen:
                seen.add(val)
                clean.append(val)
                if len(clean) >= MAX_BANS_PER_SIDE:
                    break
        return clean

    def get_draft(self) -> TeamDraft:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM team_draft WHERE id = 1").fetchone()
        if row is None:
            return TeamDraft(updated_at=utc_now_iso())
        my_role = row["my_role"] if row["my_role"] in ROLES else "MID"
        ally_side = row["ally_side"] if row["ally_side"] in ("blue", "red") else "blue"
        return TeamDraft(
            my_role=my_role,
            ally_side=ally_side,
            ally_team_id=row["ally_team_id"],
            enemy_team_id=row["enemy_team_id"],
            ally=self._normalize_draft_side(json.loads(row["ally_json"])),
            enemy=self._normalize_draft_side(json.loads(row["enemy_json"])),
            ally_bans=self._normalize_bans(json.loads(row["ally_bans_json"] or "[]")),
            enemy_bans=self._normalize_bans(json.loads(row["enemy_bans_json"] or "[]")),
            updated_at=row["updated_at"],
        )

    def update_draft(self, update: TeamDraftUpdate) -> TeamDraft:
        current = self.get_draft()
        fields = update.model_fields_set
        my_role = update.my_role or current.my_role
        ally_side = update.ally_side or current.ally_side
        ally_team_id = (
            update.ally_team_id if "ally_team_id" in fields else current.ally_team_id
        )
        enemy_team_id = (
            update.enemy_team_id if "enemy_team_id" in fields else current.enemy_team_id
        )
        ally = (
            self._normalize_draft_side(update.ally, current.ally)
            if update.ally is not None
            else current.ally
        )
        enemy = (
            self._normalize_draft_side(update.enemy, current.enemy)
            if update.enemy is not None
            else current.enemy
        )
        ally_bans = (
            self._normalize_bans(update.ally_bans)
            if update.ally_bans is not None
            else current.ally_bans
        )
        enemy_bans = (
            self._normalize_bans(update.enemy_bans)
            if update.enemy_bans is not None
            else current.enemy_bans
        )
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO team_draft (
                    id, my_role, ally_side, ally_team_id, enemy_team_id,
                    ally_json, enemy_json, ally_bans_json, enemy_bans_json, updated_at
                )
                VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    my_role = excluded.my_role,
                    ally_side = excluded.ally_side,
                    ally_team_id = excluded.ally_team_id,
                    enemy_team_id = excluded.enemy_team_id,
                    ally_json = excluded.ally_json,
                    enemy_json = excluded.enemy_json,
                    ally_bans_json = excluded.ally_bans_json,
                    enemy_bans_json = excluded.enemy_bans_json,
                    updated_at = excluded.updated_at
                """,
                (
                    my_role,
                    ally_side,
                    ally_team_id,
                    enemy_team_id,
                    to_json_str(ally),
                    to_json_str(enemy),
                    to_json_str(ally_bans),
                    to_json_str(enemy_bans),
                    now,
                ),
            )
        return self.get_draft()

    def reset_draft(self, *, my_role: str | None = None) -> TeamDraft:
        current = self.get_draft()
        empty = {role: None for role in ROLES}
        return self.update_draft(
            TeamDraftUpdate(
                my_role=my_role if my_role in ROLES else current.my_role,  # type: ignore[arg-type]
                ally_team_id=None,
                enemy_team_id=None,
                ally=empty,
                enemy=empty,
                ally_bans=[],
                enemy_bans=[],
            )
        )
