/**
 * LoL Counter Coach ローカルフロントエンドコントローラー。
 * ロール別ピックプール・定番対面の切替/設定/選択と、0トークン優先API通信を管理する。
 */

import { apiJson } from "/api.js?v=0.6.0";
import {
  appendLoadingMessage,
  appendUserMessage,
  el,
  renderAnalysisCards,
  renderChampionHero,
  renderCoachMessage,
} from "/renderer.js?v=0.6.0";

const UI_STORAGE_KEY = "lol_coach_ui_settings_v1";
const SYNC_CHANNEL_NAME = "lol_coach_sync";
const ROLES = ["TOP", "JG", "MID", "BOT", "SUP"];
const syncChannel =
  typeof BroadcastChannel !== "undefined" ? new BroadcastChannel(SYNC_CHANNEL_NAME) : null;

const DEFAULT_UI_SETTINGS = {
  theme: "hextech",
  density: "comfortable",
  font_size: "md",
  hero_mode: "normal",
};

const state = {
  champions: [],
  championMap: new Map(),
  latestPatch: "",
  profile: null,
  draft: null,
  deckMode: "pool", // "pool" | "draft"
  uiSettings: { ...DEFAULT_UI_SETTINGS },
  selectedOpponentId: null,
  selectedMyChampionId: null,
  currentOverview: null,
};

const dom = {
  patchBadge: document.getElementById("patch-badge"),
  usageBadge: document.getElementById("usage-badge"),
  btnCheckPatch: document.getElementById("btn-check-patch"),
  btnOpenSettings: document.getElementById("btn-open-settings"),
  btnShutdownServer: document.getElementById("btn-shutdown-server"),
  shutdownOverlay: document.getElementById("shutdown-overlay"),
  deckModeTabs: document.getElementById("deck-mode-tabs"),
  poolSearchControls: document.getElementById("pool-search-controls"),
  draftTopControls: document.getElementById("draft-top-controls"),
  poolDeckStrips: document.getElementById("pool-deck-strips"),
  draftDeckStrips: document.getElementById("draft-deck-strips"),
  btnOpenDraftWindow: document.getElementById("btn-open-draft-window"),
  btnResetDraftInline: document.getElementById("btn-reset-draft-inline"),
  btnEditDraftAlly: document.getElementById("btn-edit-draft-ally"),
  btnEditDraftEnemy: document.getElementById("btn-edit-draft-enemy"),
  draftAllyCount: document.getElementById("draft-ally-count"),
  draftEnemyCount: document.getElementById("draft-enemy-count"),
  draftAllyBar: document.getElementById("draft-ally-bar"),
  draftEnemyBar: document.getElementById("draft-enemy-bar"),
  roleTabs: document.getElementById("role-tabs"),
  poolRoleLabel: document.getElementById("pool-role-label"),
  oppRoleLabel: document.getElementById("opp-role-label"),
  poolCount: document.getElementById("pool-count"),
  oppCount: document.getElementById("opp-count"),
  poolStripWrap: document.getElementById("pool-strip-wrap"),
  oppStripWrap: document.getElementById("opp-strip-wrap"),
  btnWrapPool: document.getElementById("btn-wrap-pool"),
  btnWrapOpponents: document.getElementById("btn-wrap-opponents"),
  btnPresetOpponents: document.getElementById("btn-preset-opponents"),
  presetOpponentsMenu: document.getElementById("preset-opponents-menu"),
  btnPickFromPool: document.getElementById("btn-pick-from-pool"),
  poolPickerMenu: document.getElementById("pool-picker-menu"),
  myPoolChips: document.getElementById("my-pool-chips"),
  opponentChips: document.getElementById("opponent-chips"),
  searchInput: document.getElementById("champion-search"),
  suggestions: document.getElementById("search-suggestions"),
  btnAddPool: document.getElementById("btn-add-pool"),
  btnAddOpponent: document.getElementById("btn-add-opponent"),
  hero: document.getElementById("champion-hero"),
  heroModeSwitch: document.getElementById("hero-mode-switch"),
  heroIcon: document.getElementById("hero-icon"),
  heroName: document.getElementById("hero-name"),
  heroSubtitle: document.getElementById("hero-subtitle"),
  freshnessBadge: document.getElementById("freshness-badge"),
  statsInline: document.getElementById("hero-stats-inline"),
  btnRefresh: document.getElementById("btn-refresh-matchup"),
  btnEdit: document.getElementById("btn-edit-matchup"),
  btnClearOpponent: document.getElementById("btn-clear-opponent"),
  diffBanner: document.getElementById("balance-diff-banner"),
  analysisContent: document.getElementById("analysis-content"),
  toggleWebSearch: document.getElementById("toggle-web-search"),
  toggleForceRefresh: document.getElementById("toggle-force-refresh"),
  quickPrompts: document.getElementById("quick-prompts"),
  chatLog: document.getElementById("chat-log"),
  coachForm: document.getElementById("coach-form"),
  coachInput: document.getElementById("coach-input"),
  editModal: document.getElementById("edit-modal"),
  editModalTitle: document.getElementById("edit-modal-title"),
  editForm: document.getElementById("edit-matchup-form"),
  editLane: document.getElementById("edit-lane"),
  editCounters: document.getElementById("edit-counters"),
  editCounterReasons: document.getElementById("edit-counter-reasons"),
  editAvoid: document.getElementById("edit-avoid"),
  editAvoidReasons: document.getElementById("edit-avoid-reasons"),
  editTips: document.getElementById("edit-tips"),
  btnCloseModal: document.getElementById("btn-close-modal"),
  btnCancelModal: document.getElementById("btn-cancel-modal"),
  settingsModal: document.getElementById("settings-modal"),
  btnCloseSettings: document.getElementById("btn-close-settings"),
  statusApiKey: document.getElementById("status-api-key"),
  statusModel: document.getElementById("status-model"),
  statusTtl: document.getElementById("status-ttl"),
  statusCounts: document.getElementById("status-counts"),
  statusUsageSummary: document.getElementById("status-usage-summary"),
  statusUsageBreakdown: document.getElementById("status-usage-breakdown"),
  btnPurgeCache: document.getElementById("btn-purge-cache"),
  btnClearCache: document.getElementById("btn-clear-cache"),
  cacheActionMsg: document.getElementById("cache-action-msg"),
  settingTheme: document.getElementById("setting-theme"),
  settingDensity: document.getElementById("setting-density"),
  settingFont: document.getElementById("setting-font"),
  settingHeroMode: document.getElementById("setting-hero-mode"),
  tokenAddForm: document.getElementById("token-add-form"),
  tokenLabelInput: document.getElementById("token-label-input"),
  tokenKeyInput: document.getElementById("token-key-input"),
  tokenList: document.getElementById("token-list"),
  tokenActionMsg: document.getElementById("token-action-msg"),
};

function getChampionSummary(cid) {
  const key = String(cid || "").toLowerCase();
  return (
    state.championMap.get(key) || {
      id: key,
      ddragon_id: key.charAt(0).toUpperCase() + key.slice(1),
      name_ja: key,
      icon_url: `https://ddragon.leagueoflegends.com/cdn/${state.latestPatch || "16.19.1"}/img/champion/${key.charAt(0).toUpperCase() + key.slice(1)}.png`,
    }
  );
}

function findChampionByInput(raw) {
  const q = raw.trim().toLowerCase();
  if (!q) return null;
  if (state.championMap.has(q)) return state.championMap.get(q);
  return (
    state.champions.find(
      (c) =>
        c.id === q ||
        c.ddragon_id.toLowerCase() === q ||
        c.name_ja.toLowerCase() === q
    ) ||
    state.champions.find(
      (c) =>
        c.name_ja.toLowerCase().includes(q) ||
        c.ddragon_id.toLowerCase().includes(q)
    ) ||
    null
  );
}

async function refreshUsage() {
  try {
    const usage = await apiJson("/api/usage");
    dom.usageBadge.textContent = `AI使用量: 本日 ${usage.today_tokens} / 累計 ${usage.total_tokens}`;
  } catch {
    // 取得失敗時は無視
  }
}

/* --- UI Settings (Theme / Density / Font / Hero Block Size) --- */
function applyUiSettings(rawSettings) {
  const merged = { ...DEFAULT_UI_SETTINGS, ...(rawSettings || {}) };
  state.uiSettings = merged;

  const root = document.documentElement;
  root.dataset.theme = merged.theme;
  root.dataset.density = merged.density;
  root.dataset.font = merged.font_size;

  dom.hero.classList.remove("mode-normal", "mode-compact", "mode-collapsed");
  dom.hero.classList.add(`mode-${merged.hero_mode}`);

  // ヒーロー上のクイック切替と設定モーダル内の選択状態を同期
  dom.heroModeSwitch.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.heroMode === merged.hero_mode);
  });
  const syncGroup = (container, val) => {
    container.querySelectorAll(".seg-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.value === val);
    });
  };
  syncGroup(dom.settingTheme, merged.theme);
  syncGroup(dom.settingDensity, merged.density);
  syncGroup(dom.settingFont, merged.font_size);
  syncGroup(dom.settingHeroMode, merged.hero_mode);

  try {
    localStorage.setItem(UI_STORAGE_KEY, JSON.stringify(merged));
  } catch {
    // ストレージ無効環境は無視
  }
}

async function updateUiSettings(partial) {
  const next = { ...state.uiSettings, ...partial };
  applyUiSettings(next);
  if (syncChannel) {
    syncChannel.postMessage({ type: "ui_updated", uiSettings: next });
  }
  if (state.profile) {
    await saveProfilePatch({ ui_settings: next });
  }
}

/* --- Token Status & Settings Modal --- */
const PURPOSE_LABELS = {
  matchup_generate: "対策データ生成・再分析",
  custom_advice: "個別相談・複合分析",
};

function buildTokenRow({ title, subtitle = "", isMask = false, active = false, badgeText = "使用中", buttons = [] }) {
  const row = el("div", `token-item${active ? " active" : ""}`);
  const info = el("div", "token-item-info");
  info.appendChild(el("strong", "", title));
  if (subtitle) {
    info.appendChild(el("span", isMask ? "token-mask" : "kv-label", subtitle));
  }
  if (active) {
    info.appendChild(el("span", "mode-badge zero", badgeText));
  }
  row.appendChild(info);

  const actions = el("div", "token-item-actions");
  for (const cfg of buttons) {
    const btn = el("button", cfg.className, cfg.label);
    btn.type = "button";
    if (cfg.title) btn.title = cfg.title;
    btn.addEventListener("click", cfg.onClick);
    actions.appendChild(btn);
  }
  row.appendChild(actions);
  return row;
}

function renderTokenList(tokenData) {
  dom.tokenList.innerHTML = "";

  // 1. 登録済みキー一覧
  for (const item of tokenData.items) {
    const buttons = [];
    if (!item.is_active) {
      buttons.push({
        label: "切替",
        className: "btn-outline",
        onClick: () => activateSavedToken(item.id, item.label),
      });
    }
    buttons.push({
      label: "削除",
      className: "btn-danger-ghost",
      title: "この登録済みキーをDBから完全に削除します",
      onClick: () => deleteSavedToken(item.id, item.label),
    });
    dom.tokenList.appendChild(
      buildTokenRow({
        title: item.label,
        subtitle: item.masked_key,
        isMask: true,
        active: item.is_active,
        buttons,
      })
    );
  }

  // 2. .env 環境変数キー（存在する場合）
  if (tokenData.env_key_available) {
    const isEnvActive = tokenData.active_source === "env";
    dom.tokenList.appendChild(
      buildTokenRow({
        title: "環境変数 (.env)",
        subtitle: tokenData.env_key_masked,
        isMask: true,
        active: isEnvActive,
        buttons: isEnvActive
          ? []
          : [{ label: "切替", className: "btn-outline", onClick: () => switchTokenMode("env") }],
      })
    );
  }

  // 3. AIを使わない（0トークン専用・キー削除なし）モード
  const isAiOff = tokenData.active_source === "none";
  dom.tokenList.appendChild(
    buildTokenRow({
      title: "⏸️ AIを使わない（0トークン専用）",
      subtitle: "登録済みキーは保持したままAI通信を停止",
      active: isAiOff,
      badgeText: "現在の状態",
      buttons: isAiOff
        ? []
        : [{ label: "AIオフに切替", className: "btn-ghost", onClick: () => switchTokenMode("none") }],
    })
  );
}

async function runTokenAction({ url, options, successMsg, errorPrefix, onSuccess = null }) {
  try {
    const data = await apiJson(url, options);
    if (onSuccess) onSuccess(data);
    renderTokenList(data);
    await loadTokenStatus({ keepMessage: true });
    dom.tokenActionMsg.textContent = successMsg;
  } catch (err) {
    dom.tokenActionMsg.textContent = `${errorPrefix}: ${err.message}`;
  }
}

async function activateSavedToken(keyId, label) {
  await runTokenAction({
    url: `/api/tokens/${encodeURIComponent(keyId)}/activate`,
    options: { method: "POST" },
    successMsg: `「${label}」へ切り替えました`,
    errorPrefix: "切替エラー",
  });
}

async function deleteSavedToken(keyId, label) {
  await runTokenAction({
    url: `/api/tokens/${encodeURIComponent(keyId)}`,
    options: { method: "DELETE" },
    successMsg: `「${label}」を削除しました`,
    errorPrefix: "削除エラー",
  });
}

async function switchTokenMode(mode) {
  await runTokenAction({
    url: "/api/tokens/mode",
    options: { method: "POST", body: JSON.stringify({ mode }) },
    successMsg:
      mode === "none"
        ? "AIオフ（0トークン専用）へ切り替えました（登録済みキーは保持されています）"
        : "環境変数 (.env) のキーへ切り替えました",
    errorPrefix: "変更エラー",
  });
}

async function loadTokenStatus({ keepMessage = false } = {}) {
  dom.cacheActionMsg.textContent = "";
  if (!keepMessage) {
    dom.tokenActionMsg.textContent = "";
  }
  try {
    const [st, tokenData] = await Promise.all([
      apiJson("/api/settings/status"),
      apiJson("/api/tokens"),
    ]);
    renderTokenList(tokenData);

    dom.statusApiKey.textContent = st.ai_configured
      ? `✅ ${st.active_token_label} (${st.active_token_masked})`
      : "⏸️ AIオフ（0トークン専用）";
    dom.statusModel.textContent = st.model;
    dom.statusTtl.textContent = `パッチ確認 ${st.patch_check_ttl_hours}時間ごと / AI回答保存 ${st.ai_cache_ttl_days}日間`;
    dom.statusCounts.textContent = `対策データ ${st.matchup_count}体 / AI相談履歴 ${st.ai_cache_count}件`;

    const u = st.usage;
    dom.statusUsageSummary.textContent =
      `本日: ${u.today_calls}回（${u.today_tokens} トークン） / 累計: ${u.total_calls}回（${u.total_tokens} トークン）`;

    dom.statusUsageBreakdown.innerHTML = "";
    const entries = Object.entries(u.by_purpose || {});
    if (entries.length === 0) {
      dom.statusUsageBreakdown.appendChild(
        el("span", "kv-label", "まだAI利用履歴はありません（すべて0トークンで動作中）")
      );
    } else {
      for (const [key, tokens] of entries) {
        const label = PURPOSE_LABELS[key] || key;
        dom.statusUsageBreakdown.appendChild(
          el("span", "stat-tag", `${label}: ${tokens} トークン`)
        );
      }
    }
  } catch (err) {
    dom.statusUsageSummary.textContent = `取得エラー: ${err.message}`;
  }
}

async function openSettingsModal() {
  dom.settingsModal.classList.remove("hidden");
  await loadTokenStatus();
}

function closeSettingsModal() {
  dom.settingsModal.classList.add("hidden");
}

function buildChampionChip({
  info,
  selected = false,
  verdict = null,
  onSelect,
  onRemove,
  removeTitle,
  onAsOpponent = null,
}) {
  const verdictCls = verdict === "good" ? " verdict-good" : verdict === "bad" ? " verdict-bad" : "";
  const chip = el("div", `champ-chip${selected ? " selected" : ""}${verdictCls}`);

  const img = el("img");
  img.src = info.icon_url;
  img.alt = info.name_ja;
  chip.appendChild(img);
  chip.appendChild(el("span", "", info.name_ja));

  if (verdict === "good") {
    chip.appendChild(el("span", "chip-badge good", "有利"));
  } else if (verdict === "bad") {
    chip.appendChild(el("span", "chip-badge bad", "NG"));
  }

  if (onAsOpponent) {
    const asOpp = el("button", "chip-as-opp", "⚔");
    asOpp.type = "button";
    asOpp.title = "このチャンピオンを対面として表示（定番対面にも追加）";
    asOpp.addEventListener("click", async (ev) => {
      ev.stopPropagation();
      await onAsOpponent();
    });
    chip.appendChild(asOpp);
  }

  const rm = el("button", "chip-remove", "×");
  rm.type = "button";
  rm.title = removeTitle;
  rm.addEventListener("click", async (ev) => {
    ev.stopPropagation();
    await onRemove();
  });
  chip.appendChild(rm);

  chip.addEventListener("click", onSelect);
  return chip;
}

function renderRoleDeck() {
  if (!state.profile) return;
  const role = state.profile.active_role;

  dom.roleTabs.querySelectorAll(".role-tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.role === role);
  });
  dom.poolRoleLabel.textContent = role;
  dom.oppRoleLabel.textContent = role;

  // 対面に対する自分の持ちチャンプ相性マップ
  const verdictMap = new Map();
  if (state.currentOverview?.pool_matches) {
    for (const pm of state.currentOverview.pool_matches) {
      verdictMap.set(pm.champion_id, pm.verdict);
    }
  }

  // 自分のロール別持ちチャンプ
  dom.myPoolChips.innerHTML = "";
  const pool = state.profile.role_pools[role] || [];
  dom.poolCount.textContent = `${pool.length}体`;
  if (pool.length === 0) {
    dom.myPoolChips.appendChild(
      el("span", "hero-subtitle", "未登録（検索して「＋ 持ちチャンプに追加」で設定）")
    );
  }
  for (const cid of pool) {
    dom.myPoolChips.appendChild(
      buildChampionChip({
        info: getChampionSummary(cid),
        selected: state.selectedMyChampionId === cid,
        verdict: verdictMap.get(cid),
        onSelect: () => toggleMyChampion(cid),
        onRemove: () => removeFromRoleList("role_pools", cid),
        removeTitle: "持ちチャンプから削除",
        onAsOpponent: () => selectPoolChampAsOpponent(cid),
      })
    );
  }

  // ロール別の定番対面
  dom.opponentChips.innerHTML = "";
  const opponents = state.profile.role_opponents[role] || [];
  dom.oppCount.textContent = `${opponents.length}体`;
  if (opponents.length === 0) {
    dom.opponentChips.appendChild(
      el("span", "hero-subtitle", "未登録（検索して「＋ 定番対面に追加」で設定）")
    );
  }
  for (const cid of opponents) {
    dom.opponentChips.appendChild(
      buildChampionChip({
        info: getChampionSummary(cid),
        selected: state.selectedOpponentId === cid,
        onSelect: () => selectOpponent(cid),
        onRemove: () => removeFromRoleList("role_opponents", cid),
        removeTitle: "定番対面から削除",
      })
    );
  }

  requestAnimationFrame(updateAllStripOverflowIndicators);
}

/* --- 5v5 Team Draft Mode & Separate Window Sync --- */
function setDeckMode(mode) {
  state.deckMode = mode === "draft" ? "draft" : "pool";
  const isDraft = state.deckMode === "draft";

  dom.deckModeTabs.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.deckMode === state.deckMode);
  });
  dom.roleTabs.classList.toggle("hidden", isDraft);
  dom.poolSearchControls.classList.toggle("hidden", isDraft);
  dom.poolDeckStrips.classList.toggle("hidden", isDraft);
  dom.draftTopControls.classList.toggle("hidden", !isDraft);
  dom.draftDeckStrips.classList.toggle("hidden", !isDraft);

  if (isDraft) {
    renderDraftDeck();
  } else {
    renderRoleDeck();
  }
}

function openDraftWindow() {
  window.open(
    "/draft.html",
    "lol_draft_editor",
    "width=1280,height=900,resizable=yes,scrollbars=yes"
  );
}

async function resetDraftInline() {
  state.draft = await apiJson("/api/draft/reset", { method: "POST" });
  renderDraftDeck();
  if (syncChannel) {
    syncChannel.postMessage({ type: "draft_updated", draft: state.draft });
  }
}

function renderDraftDeck() {
  if (!state.draft) return;
  const myRole = state.draft.my_role || "MID";

  const renderBar = (container, countEl, side) => {
    container.innerHTML = "";
    const sideMap = state.draft[side] || {};
    let filled = 0;

    for (const role of ROLES) {
      const cid = sideMap[role];
      if (cid) filled += 1;

      const isSelected =
        (side === "enemy" && cid && state.selectedOpponentId === cid) ||
        (side === "ally" && cid && state.selectedMyChampionId === cid);
      const isMyRole = side === "ally" && role === myRole;

      const slot = el(
        "button",
        `draft-inline-slot${cid ? "" : " is-empty"}${isSelected ? " selected" : ""}${isMyRole ? " is-my-role" : ""}`
      );
      slot.type = "button";
      slot.appendChild(el("span", "draft-slot-role-tag", role));

      if (cid) {
        const info = getChampionSummary(cid);
        const img = el("img");
        img.src = info.icon_url;
        img.alt = info.name_ja;
        slot.appendChild(img);
        slot.appendChild(el("span", "draft-inline-name", info.name_ja));
      } else {
        slot.appendChild(el("span", "draft-inline-name", "未設定"));
      }

      slot.addEventListener("click", async () => {
        if (!cid) {
          openDraftWindow();
          return;
        }
        if (side === "enemy") {
          // 敵レーン選択時は同レーンの自チーム枠があれば自動で1v1比較対象にセット
          const sameLaneAlly = state.draft.ally?.[role] || null;
          state.selectedMyChampionId = sameLaneAlly && sameLaneAlly !== cid ? sameLaneAlly : null;
          await selectOpponent(cid, role);
        } else {
          await toggleMyChampion(cid);
        }
        renderDraftDeck();
      });

      container.appendChild(slot);
    }

    countEl.textContent = `${filled}/5`;
  };

  renderBar(dom.draftAllyBar, dom.draftAllyCount, "ally");
  renderBar(dom.draftEnemyBar, dom.draftEnemyCount, "enemy");
}

function updateStripOverflow(wrapEl, stripEl) {
  if (!wrapEl || !stripEl) return;
  if (wrapEl.classList.contains("wrapped")) {
    wrapEl.classList.remove("has-left", "has-right");
    return;
  }
  const maxScroll = stripEl.scrollWidth - stripEl.clientWidth;
  const hasLeft = stripEl.scrollLeft > 4;
  const hasRight = maxScroll - stripEl.scrollLeft > 4;
  wrapEl.classList.toggle("has-left", hasLeft);
  wrapEl.classList.toggle("has-right", hasRight);
}

function updateAllStripOverflowIndicators() {
  updateStripOverflow(dom.poolStripWrap, dom.myPoolChips);
  updateStripOverflow(dom.oppStripWrap, dom.opponentChips);
}

async function selectPoolChampAsOpponent(cid) {
  await addToRoleList("role_opponents", cid);
  await selectOpponent(cid);
}

async function addAllPoolToOpponents() {
  if (!state.profile) return;
  const role = state.profile.active_role;
  const pool = state.profile.role_pools[role] || [];
  if (pool.length === 0) return;

  const mapCopy = structuredClone(state.profile.role_opponents);
  const current = mapCopy[role] || [];
  let changed = false;
  for (const cid of pool) {
    if (!current.includes(cid)) {
      current.push(cid);
      changed = true;
    }
  }
  if (changed) {
    mapCopy[role] = current;
    await saveProfilePatch({ role_opponents: mapCopy });
  }
  dom.poolPickerMenu.classList.add("hidden");
}

async function applyOpponentPresets({ role = null, overwrite = false }) {
  state.profile = await apiJson("/api/profile/opponents/presets", {
    method: "POST",
    body: JSON.stringify({ role, overwrite }),
  });
  dom.presetOpponentsMenu.classList.add("hidden");
  renderRoleDeck();
}

function renderPresetOpponentsMenu() {
  if (!state.profile) return;
  const role = state.profile.active_role;
  dom.presetOpponentsMenu.innerHTML = "";
  dom.presetOpponentsMenu.appendChild(
    el("div", "pool-picker-header", "高ピック率の定番対面（各レーン12体）")
  );

  const actions = [
    {
      label: `＋ ${role} に人気チャンプを追加`,
      status: "既存維持",
      onClick: () => applyOpponentPresets({ role, overwrite: false }),
    },
    {
      label: "＋ 全5ロールに一括追加",
      status: "既存維持",
      onClick: () => applyOpponentPresets({ role: null, overwrite: false }),
    },
    {
      label: `↺ ${role} を人気チャンプ12体でリセット`,
      status: "上書き",
      onClick: () => applyOpponentPresets({ role, overwrite: true }),
    },
  ];

  for (const act of actions) {
    const btn = el("button", "pool-picker-item");
    btn.type = "button";
    btn.appendChild(el("span", "", act.label));
    btn.appendChild(el("span", "pool-picker-status", act.status));
    btn.addEventListener("click", act.onClick);
    dom.presetOpponentsMenu.appendChild(btn);
  }
}

function renderPoolPickerMenu() {
  if (!state.profile) return;
  const role = state.profile.active_role;
  const pool = state.profile.role_pools[role] || [];
  const opponents = new Set(state.profile.role_opponents[role] || []);

  dom.poolPickerMenu.innerHTML = "";
  dom.poolPickerMenu.appendChild(
    el("div", "pool-picker-header", `${role} の持ちチャンプから対面を選択・追加`)
  );

  if (pool.length === 0) {
    dom.poolPickerMenu.appendChild(
      el("div", "pool-picker-header", "このロールの持ちチャンプはまだありません")
    );
    return;
  }

  for (const cid of pool) {
    const info = getChampionSummary(cid);
    const btn = el("button", "pool-picker-item");
    btn.type = "button";

    const img = el("img");
    img.src = info.icon_url;
    img.alt = info.name_ja;
    btn.appendChild(img);
    btn.appendChild(el("span", "", info.name_ja));
    btn.appendChild(
      el("span", "pool-picker-status", opponents.has(cid) ? "✓ 追加済・表示" : "＋ 追加して表示")
    );

    btn.addEventListener("click", async () => {
      dom.poolPickerMenu.classList.add("hidden");
      await selectPoolChampAsOpponent(cid);
    });
    dom.poolPickerMenu.appendChild(btn);
  }

  const missingCount = pool.filter((cid) => !opponents.has(cid)).length;
  if (missingCount > 0) {
    const footer = el("div", "pool-picker-footer");
    const allBtn = el(
      "button",
      "pool-picker-all-btn",
      `＋ 未追加 ${missingCount}体をまとめて定番対面へ追加`
    );
    allBtn.type = "button";
    allBtn.addEventListener("click", addAllPoolToOpponents);
    footer.appendChild(allBtn);
    dom.poolPickerMenu.appendChild(footer);
  }
}

async function saveProfilePatch(patch) {
  state.profile = await apiJson("/api/profile", {
    method: "PUT",
    body: JSON.stringify(patch),
  });
  renderRoleDeck();
}

async function addToRoleList(field, cid) {
  if (!state.profile || !cid) return;
  const role = state.profile.active_role;
  const mapCopy = structuredClone(state.profile[field]);
  const list = mapCopy[role] || [];
  if (!list.includes(cid)) {
    list.push(cid);
    mapCopy[role] = list;
    await saveProfilePatch({ [field]: mapCopy });
    if (field === "role_pools" && state.selectedOpponentId) {
      await loadOverview(state.selectedOpponentId);
    }
  }
}

async function removeFromRoleList(field, cid) {
  if (!state.profile) return;
  const role = state.profile.active_role;
  const mapCopy = structuredClone(state.profile[field]);
  mapCopy[role] = (mapCopy[role] || []).filter((x) => x !== cid);
  if (field === "role_pools" && state.selectedMyChampionId === cid) {
    state.selectedMyChampionId = null;
  }
  await saveProfilePatch({ [field]: mapCopy });
  if (state.selectedOpponentId) {
    await loadOverview(state.selectedOpponentId);
  }
}

function clearSelectedOpponent() {
  state.selectedOpponentId = null;
  state.selectedMyChampionId = null;
  state.currentOverview = null;
  dom.hero.classList.add("hidden");
  dom.diffBanner.classList.add("hidden");
  dom.quickPrompts.classList.add("hidden");
  dom.analysisContent.innerHTML = "";
  const card = el("div", "empty-card");
  card.appendChild(
    document.createTextNode(
      "⚔️ 上の「定番の対面」または検索からチャンピオンを選ぶと、対策・スキルCD・持ちチャンプ相性を "
    )
  );
  card.appendChild(el("strong", "", "0トークン"));
  card.appendChild(document.createTextNode(" で表示します。"));
  dom.analysisContent.appendChild(card);
  renderRoleDeck();
  if (state.deckMode === "draft") {
    renderDraftDeck();
  }
}

async function switchRole(newRole) {
  if (!state.profile || state.profile.active_role === newRole) return;
  state.selectedMyChampionId = null;
  await saveProfilePatch({ active_role: newRole });
  if (state.selectedOpponentId) {
    await loadOverview(state.selectedOpponentId);
  } else {
    renderRoleDeck();
  }
}

async function toggleMyChampion(cid) {
  state.selectedMyChampionId = state.selectedMyChampionId === cid ? null : cid;
  renderRoleDeck();
  if (state.selectedOpponentId) {
    await loadOverview(state.selectedOpponentId);
  }
}

async function selectOpponent(cid, roleOverride = null) {
  state.selectedOpponentId = cid;
  if (state.selectedMyChampionId === cid) {
    state.selectedMyChampionId = null;
  }
  await loadOverview(cid, roleOverride);
}

async function loadOverview(query, roleOverride = null) {
  const role =
    roleOverride ||
    (state.deckMode === "draft" ? state.draft?.my_role : null) ||
    state.profile?.active_role ||
    "MID";
  const params = new URLSearchParams({ role });
  if (state.selectedMyChampionId) {
    params.set("my_champion", state.selectedMyChampionId);
  }
  try {
    const overview = await apiJson(
      `/api/champions/${encodeURIComponent(query)}?${params.toString()}`
    );
    state.currentOverview = overview;
    state.selectedOpponentId = overview.champion.id;
    dom.hero.classList.remove("hidden");
    dom.quickPrompts.classList.remove("hidden");
    renderChampionHero(overview, dom);
    renderAnalysisCards(overview, dom.analysisContent, {
      onSelectMyChampion: (cid) => toggleMyChampion(cid),
      onAskHeadToHead: () => sendQuickPrompt("h2h"),
    });
    renderRoleDeck();
    if (state.deckMode === "draft") {
      renderDraftDeck();
    }
  } catch (err) {
    dom.analysisContent.innerHTML = "";
    dom.analysisContent.appendChild(el("div", "empty-card", `エラー: ${err.message}`));
  }
}

async function refreshCurrentMatchup() {
  if (!state.selectedOpponentId) return;
  dom.btnRefresh.disabled = true;
  const origText = dom.btnRefresh.textContent;
  dom.btnRefresh.textContent = "分析中…";

  const champName = state.currentOverview?.champion?.name_ja || state.selectedOpponentId;
  const loading = appendLoadingMessage(dom.chatLog, `${champName} の対策をAIで分析中`);
  const retryFn = () => refreshCurrentMatchup();
  try {
    const params = new URLSearchParams({
      role:
        (state.deckMode === "draft" ? state.draft?.my_role : null) ||
        state.profile?.active_role ||
        "MID",
      use_web_search: String(dom.toggleWebSearch.checked),
    });
    const res = await apiJson(
      `/api/matchups/${encodeURIComponent(state.selectedOpponentId)}/refresh?${params.toString()}`,
      { method: "POST" }
    );
    renderCoachMessage(loading, res, { onRetry: retryFn, onOpenSettings: openSettingsModal });
    await loadOverview(state.selectedOpponentId);
    await refreshUsage();
  } catch (err) {
    renderCoachMessage(
      loading,
      {
        mode: "error",
        error_code: err.code || "network",
        error_retryable: typeof err.retryable === "boolean" ? err.retryable : true,
        summary_text: err.message,
      },
      { onRetry: retryFn, onOpenSettings: openSettingsModal }
    );
  } finally {
    dom.btnRefresh.disabled = false;
    if (dom.btnRefresh.textContent === "分析中…") {
      dom.btnRefresh.textContent = origText;
    }
  }
}

async function sendCoachQuery(message, { forceAi = false } = {}) {
  const trimmed = message.trim();
  if (!trimmed && !state.selectedOpponentId) return;

  const submitBtn = dom.coachForm.querySelector('button[type="submit"]');
  if (submitBtn) submitBtn.disabled = true;

  appendUserMessage(dom.chatLog, trimmed || "選択中の対面を分析");
  const loading = appendLoadingMessage(dom.chatLog, "分析中");
  const retryFn = () => sendCoachQuery(trimmed, { forceAi });

  try {
    const activeRole =
      (state.deckMode === "draft" ? state.draft?.my_role : null) ||
      state.profile?.active_role ||
      "MID";
    const res = await apiJson("/api/coach", {
      method: "POST",
      body: JSON.stringify({
        message: trimmed,
        role: activeRole,
        opponent_id: state.selectedOpponentId,
        my_champion_id: state.selectedMyChampionId,
        use_draft: state.deckMode === "draft",
        force_ai: forceAi,
        force_refresh: dom.toggleForceRefresh.checked,
        use_web_search: dom.toggleWebSearch.checked,
      }),
    });
    renderCoachMessage(loading, res, { onRetry: retryFn, onOpenSettings: openSettingsModal });
    if (res.opponent) {
      state.selectedOpponentId = res.opponent.id;
      await loadOverview(res.opponent.id);
    }
    await refreshUsage();
  } catch (err) {
    renderCoachMessage(
      loading,
      {
        mode: "error",
        error_code: err.code || "network",
        error_retryable: typeof err.retryable === "boolean" ? err.retryable : true,
        summary_text: err.message,
      },
      { onRetry: retryFn, onOpenSettings: openSettingsModal }
    );
  } finally {
    if (submitBtn) submitBtn.disabled = false;
  }
}

function sendQuickPrompt(template) {
  const role =
    (state.deckMode === "draft" ? state.draft?.my_role : null) ||
    state.profile?.active_role ||
    "MID";
  const oppName = state.currentOverview?.champion?.name_ja || "対面";
  const myInfo = state.selectedMyChampionId
    ? getChampionSummary(state.selectedMyChampionId)
    : null;

  if (template === "h2h") {
    if (!state.selectedOpponentId) return;
    const msg = myInfo
      ? `${role}で自分が${myInfo.name_ja}、対面が${oppName}の時の具体的な勝ち方・ウェーブ管理・CDの狙い目を教えて`
      : `${role}で対面${oppName}に対する自分の持ちチャンプでの勝ち方を教えて`;
    sendCoachQuery(msg, { forceAi: true });
  } else if (template === "pool") {
    if (!state.selectedOpponentId) return;
    sendCoachQuery(
      `${role}で対面${oppName}に対して、自分の持ちチャンプからどれを出すべきか優先順位と理由を教えて`,
      { forceAi: true }
    );
  } else if (template === "jg") {
    if (!state.selectedOpponentId) return;
    sendCoachQuery(
      `${role}で対面${oppName}のとき、敵JGのガンクを警戒した序盤のウェーブ管理と視界の置き方は？`,
      { forceAi: true }
    );
  }
}

/* --- Search Autocomplete --- */
function renderSuggestions(query) {
  const q = query.trim().toLowerCase();
  if (!q) {
    dom.suggestions.classList.add("hidden");
    return;
  }
  const matches = state.champions
    .filter(
      (c) =>
        c.name_ja.toLowerCase().includes(q) ||
        c.ddragon_id.toLowerCase().includes(q) ||
        c.id.includes(q)
    )
    .slice(0, 10);

  if (matches.length === 0) {
    dom.suggestions.classList.add("hidden");
    return;
  }

  dom.suggestions.innerHTML = "";
  for (const c of matches) {
    const item = el("div", "suggestion-item");
    const img = el("img");
    img.src = c.icon_url;
    img.alt = c.name_ja;
    item.appendChild(img);
    item.appendChild(el("span", "", c.name_ja));
    item.appendChild(el("span", "sub-id", c.ddragon_id));
    item.addEventListener("click", () => {
      dom.searchInput.value = c.name_ja;
      dom.suggestions.classList.add("hidden");
      selectOpponent(c.id);
    });
    dom.suggestions.appendChild(item);
  }
  dom.suggestions.classList.remove("hidden");
}

/* --- Manual Edit Modal --- */
function openEditModal() {
  if (!state.currentOverview) return;
  const { champion, matchup } = state.currentOverview;
  dom.editModalTitle.textContent = `✏️ ${champion.name_ja} の対策を手動編集（0トークン保存）`;
  dom.editLane.value = matchup?.lane || state.profile?.active_role || "Mid";
  dom.editCounters.value = (matchup?.recommended_counters || []).join(", ");
  dom.editCounterReasons.value = matchup?.counter_reasons || "";
  dom.editAvoid.value = (matchup?.do_not_pick || []).join(", ");
  dom.editAvoidReasons.value = matchup?.do_not_pick_reasons || "";
  dom.editTips.value = matchup?.playstyle_tips || "";
  dom.editModal.classList.remove("hidden");
}

function closeEditModal() {
  dom.editModal.classList.add("hidden");
}

async function saveManualMatchup(ev) {
  ev.preventDefault();
  if (!state.currentOverview) return;
  const cid = state.currentOverview.champion.id;
  const splitList = (val) =>
    val
      .split(/[,、\n]/)
      .map((s) => s.trim())
      .filter(Boolean);

  await apiJson(`/api/matchups/${encodeURIComponent(cid)}`, {
    method: "PUT",
    body: JSON.stringify({
      champion_name: state.currentOverview.champion.ddragon_id,
      lane: dom.editLane.value.trim() || "Mid",
      recommended_counters: splitList(dom.editCounters.value),
      counter_reasons: dom.editCounterReasons.value.trim(),
      do_not_pick: splitList(dom.editAvoid.value),
      do_not_pick_reasons: dom.editAvoidReasons.value.trim(),
      playstyle_tips: dom.editTips.value.trim(),
    }),
  });
  closeEditModal();
  await loadOverview(cid);
}

/* --- Event Bindings & Bootstrap --- */
function bindEvents() {
  dom.deckModeTabs.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => setDeckMode(btn.dataset.deckMode));
  });
  dom.btnOpenDraftWindow.addEventListener("click", openDraftWindow);
  dom.btnEditDraftAlly.addEventListener("click", openDraftWindow);
  dom.btnEditDraftEnemy.addEventListener("click", openDraftWindow);
  dom.btnResetDraftInline.addEventListener("click", resetDraftInline);

  // 別ウィンドウ（draft.html）からのリアルタイム同期を受信
  if (syncChannel) {
    syncChannel.onmessage = (ev) => {
      if (ev.data?.type === "draft_updated" && ev.data.draft) {
        state.draft = ev.data.draft;
        renderDraftDeck();
      }
    };
  }
  window.addEventListener("storage", async (ev) => {
    if (ev.key === "lol_coach_draft_ping") {
      state.draft = await apiJson("/api/draft");
      renderDraftDeck();
    }
  });

  dom.roleTabs.querySelectorAll(".role-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchRole(btn.dataset.role));
  });

  // 横スクロールインジケーター（フェード・矢印・マウスホイール横送り・折り返し展開）
  const wireStrip = (wrapEl, stripEl, toggleBtn) => {
    stripEl.addEventListener("scroll", () => updateStripOverflow(wrapEl, stripEl));
    stripEl.addEventListener(
      "wheel",
      (ev) => {
        if (wrapEl.classList.contains("wrapped")) return;
        if (Math.abs(ev.deltaY) > Math.abs(ev.deltaX) && stripEl.scrollWidth > stripEl.clientWidth) {
          ev.preventDefault();
          stripEl.scrollLeft += ev.deltaY;
        }
      },
      { passive: false }
    );
    toggleBtn.addEventListener("click", () => {
      const isWrapped = wrapEl.classList.toggle("wrapped");
      toggleBtn.classList.toggle("active", isWrapped);
      toggleBtn.textContent = isWrapped ? "1行" : "全表示";
      requestAnimationFrame(() => updateStripOverflow(wrapEl, stripEl));
    });
  };
  wireStrip(dom.poolStripWrap, dom.myPoolChips, dom.btnWrapPool);
  wireStrip(dom.oppStripWrap, dom.opponentChips, dom.btnWrapOpponents);

  document.querySelectorAll(".strip-nav").forEach((navBtn) => {
    navBtn.addEventListener("click", () => {
      const target = document.getElementById(navBtn.dataset.scrollTarget);
      const dir = Number(navBtn.dataset.dir || 1);
      if (target) {
        target.scrollBy({ left: dir * 240, behavior: "smooth" });
      }
    });
  });

  window.addEventListener("resize", updateAllStripOverflowIndicators);

  dom.searchInput.addEventListener("input", () => renderSuggestions(dom.searchInput.value));
  dom.searchInput.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      dom.suggestions.classList.add("hidden");
      const hit = findChampionByInput(dom.searchInput.value);
      selectOpponent(hit ? hit.id : dom.searchInput.value.trim());
    }
  });
  document.addEventListener("click", (ev) => {
    if (!dom.searchInput.contains(ev.target) && !dom.suggestions.contains(ev.target)) {
      dom.suggestions.classList.add("hidden");
    }
    if (!dom.btnPickFromPool.contains(ev.target) && !dom.poolPickerMenu.contains(ev.target)) {
      dom.poolPickerMenu.classList.add("hidden");
    }
    if (!dom.btnPresetOpponents.contains(ev.target) && !dom.presetOpponentsMenu.contains(ev.target)) {
      dom.presetOpponentsMenu.classList.add("hidden");
    }
  });

  dom.btnPresetOpponents.addEventListener("click", (ev) => {
    ev.stopPropagation();
    dom.poolPickerMenu.classList.add("hidden");
    const isHidden = dom.presetOpponentsMenu.classList.contains("hidden");
    if (isHidden) {
      renderPresetOpponentsMenu();
      dom.presetOpponentsMenu.classList.remove("hidden");
    } else {
      dom.presetOpponentsMenu.classList.add("hidden");
    }
  });

  dom.btnPickFromPool.addEventListener("click", (ev) => {
    ev.stopPropagation();
    dom.presetOpponentsMenu.classList.add("hidden");
    const isHidden = dom.poolPickerMenu.classList.contains("hidden");
    if (isHidden) {
      renderPoolPickerMenu();
      dom.poolPickerMenu.classList.remove("hidden");
    } else {
      dom.poolPickerMenu.classList.add("hidden");
    }
  });

  dom.btnAddPool.addEventListener("click", async () => {
    const hit = findChampionByInput(dom.searchInput.value);
    const targetId = hit ? hit.id : state.selectedOpponentId;
    if (targetId) {
      await addToRoleList("role_pools", targetId);
      dom.searchInput.value = "";
    }
  });

  dom.btnAddOpponent.addEventListener("click", async () => {
    const hit = findChampionByInput(dom.searchInput.value);
    const targetId = hit ? hit.id : state.selectedOpponentId;
    if (targetId) {
      await addToRoleList("role_opponents", targetId);
      dom.searchInput.value = "";
    }
  });

  dom.btnCheckPatch.addEventListener("click", async () => {
    dom.btnCheckPatch.disabled = true;
    dom.btnCheckPatch.textContent = "確認中...";
    try {
      const res = await apiJson("/api/patch/check", { method: "POST" });
      state.latestPatch = res.latest_patch;
      dom.patchBadge.textContent = `Patch ${res.latest_patch}`;
      if (state.selectedOpponentId) {
        await loadOverview(state.selectedOpponentId);
      }
    } finally {
      dom.btnCheckPatch.disabled = false;
      dom.btnCheckPatch.textContent = "🔄 パッチ確認";
    }
  });

  dom.btnRefresh.addEventListener("click", refreshCurrentMatchup);
  dom.btnEdit.addEventListener("click", openEditModal);
  dom.btnClearOpponent.addEventListener("click", clearSelectedOpponent);
  dom.btnCloseModal.addEventListener("click", closeEditModal);
  dom.btnCancelModal.addEventListener("click", closeEditModal);
  dom.editForm.addEventListener("submit", saveManualMatchup);

  // 設定・トークン状況モーダル & ヒーロー表示切替
  dom.btnOpenSettings.addEventListener("click", openSettingsModal);
  dom.usageBadge.addEventListener("click", openSettingsModal);
  dom.btnCloseSettings.addEventListener("click", closeSettingsModal);

  // ブラウザからワンクリックでローカルサーバー停止
  dom.btnShutdownServer.addEventListener("click", async () => {
    if (!window.confirm("LoL Counter Coach のローカルサーバーを停止しますか？")) {
      return;
    }
    dom.btnShutdownServer.disabled = true;
    try {
      const res = await fetch("/api/server/shutdown", { method: "POST" });
      if (res.status === 404 || res.status === 405) {
        window.alert(
          "起動中のサーバーが旧バージョンのため停止APIがありません。\n一度ターミナルで Ctrl+C（または stop_coach.command）して再起動してください。"
        );
        dom.btnShutdownServer.disabled = false;
        return;
      }
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        window.alert(`停止に失敗しました: ${body.detail || `HTTP ${res.status}`}`);
        dom.btnShutdownServer.disabled = false;
        return;
      }
    } catch {
      // レスポンス直後に終了して接続が切れた場合は正常停止とみなす
    }
    dom.shutdownOverlay.classList.remove("hidden");
  });
  dom.settingsModal.addEventListener("click", (ev) => {
    if (ev.target === dom.settingsModal) closeSettingsModal();
  });

  dom.heroModeSwitch.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => updateUiSettings({ hero_mode: btn.dataset.heroMode }));
  });

  const bindSegGroup = (container, key) => {
    container.querySelectorAll(".seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => updateUiSettings({ [key]: btn.dataset.value }));
    });
  };
  bindSegGroup(dom.settingTheme, "theme");
  bindSegGroup(dom.settingDensity, "density");
  bindSegGroup(dom.settingFont, "font_size");
  bindSegGroup(dom.settingHeroMode, "hero_mode");

  dom.btnPurgeCache.addEventListener("click", async () => {
    const res = await apiJson("/api/cache/purge", { method: "POST" });
    await loadTokenStatus();
    dom.cacheActionMsg.textContent = `期限切れのAI回答履歴を ${res.deleted} 件整理しました`;
  });

  dom.btnClearCache.addEventListener("click", async () => {
    const res = await apiJson("/api/cache", { method: "DELETE" });
    await loadTokenStatus();
    dom.cacheActionMsg.textContent = `AI相談の履歴を ${res.deleted} 件消去しました（対策データはそのまま残っています）`;
  });

  // Gemini APIキー追加イベント
  dom.tokenAddForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const label = dom.tokenLabelInput.value.trim();
    const apiKey = dom.tokenKeyInput.value.trim();
    if (!label || !apiKey) return;
    await runTokenAction({
      url: "/api/tokens",
      options: {
        method: "POST",
        body: JSON.stringify({ label, api_key: apiKey, activate: true }),
      },
      successMsg: `APIキー「${label}」を追加して切り替えました`,
      errorPrefix: "追加エラー",
      onSuccess: () => {
        dom.tokenLabelInput.value = "";
        dom.tokenKeyInput.value = "";
      },
    });
  });

  dom.quickPrompts.querySelectorAll(".prompt-pill").forEach((pill) => {
    pill.addEventListener("click", () => sendQuickPrompt(pill.dataset.template));
  });

  dom.coachForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const text = dom.coachInput.value.trim();
    if (!text) return;
    dom.coachInput.value = "";
    await sendCoachQuery(text, { forceAi: false });
  });
}

async function init() {
  // 起動時のチラつき防止のためローカル保存済みUI設定を先行適用
  try {
    const cachedUi = JSON.parse(localStorage.getItem(UI_STORAGE_KEY) || "null");
    if (cachedUi) applyUiSettings(cachedUi);
  } catch {
    applyUiSettings(DEFAULT_UI_SETTINGS);
  }

  bindEvents();
  const [champData, profile, draft] = await Promise.all([
    apiJson("/api/champions"),
    apiJson("/api/profile"),
    apiJson("/api/draft").catch(() => ({
      my_role: "MID",
      ally: { TOP: null, JG: null, MID: null, BOT: null, SUP: null },
      enemy: { TOP: null, JG: null, MID: null, BOT: null, SUP: null },
    })),
  ]);

  state.latestPatch = champData.latest_patch;
  state.champions = champData.champions || [];
  state.championMap = new Map(state.champions.map((c) => [c.id, c]));
  state.profile = profile;
  state.draft = draft;
  applyUiSettings(profile.ui_settings);

  dom.patchBadge.textContent = `Patch ${state.latestPatch}`;
  clearSelectedOpponent();
  renderDraftDeck();
  await refreshUsage();
}

init().catch((err) => {
  dom.analysisContent.innerHTML = "";
  dom.analysisContent.appendChild(
    el("div", "empty-card", `初期化エラー: ${err.message}`)
  );
});
