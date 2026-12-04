/**
 * 5v5 チーム編成 & BAN/Pick 戦略画面（draft.html）。
 * - 上段: BAN 10枠 ＋ 2カラム 5v5 編成ボード（左: 自チーム / 右: 敵チーム固定、Blue/Redサイド切替）
 * - 各チーム上部に 1〜10 のラジオボタンと個別「💾 チームNを保存」ボタン（チーム名・モーダルなし）
 * - 各レーン最大5体（先頭が★主力）：下段からドラッグ＆ドロップで追加、チップクリックで主力切替、枠外ドラッグで削除
 * - 下段: 選択中レーンの持ちチャンプ帯 ＋ 全チャンピオン一覧（＊＋TOP/JG/MID/BOT/SUPフィルタ＋検索）
 * - 最下段: 0トークンBAN影響＆敵Pick予想 ＋ キャッシュ付き Gemini AI BAN/Pick戦略＆拡張チャンプ提案
 */

import { apiJson } from "/api.js?v=0.6.0";
import { el } from "/renderer.js?v=0.6.0";

const UI_STORAGE_KEY = "lol_coach_ui_settings_v1";
const SYNC_CHANNEL_NAME = "lol_coach_sync";
const ROLES = ["TOP", "JG", "MID", "BOT", "SUP"];
const MAX_SLOTS = 10;
const MAX_BANS = 5;
const MAX_ROLE_POOL = 5;

const syncChannel =
  typeof BroadcastChannel !== "undefined" ? new BroadcastChannel(SYNC_CHANNEL_NAME) : null;

function emptyPools() {
  return { TOP: [], JG: [], MID: [], BOT: [], SUP: [] };
}

function clonePools(src) {
  const out = emptyPools();
  for (const r of ROLES) {
    out[r] = [...(src?.[r] || [])].slice(0, MAX_ROLE_POOL);
  }
  return out;
}

function parseSlotNum(teamId, fallback) {
  if (!teamId || !String(teamId).startsWith("slot_")) return fallback;
  const n = Number(String(teamId).split("_")[1]);
  return Number.isInteger(n) && n >= 1 && n <= MAX_SLOTS ? n : fallback;
}

const state = {
  champions: [],
  championMap: new Map(),
  latestPatch: "",
  profile: null,
  draft: null,
  slots: [], // 1..10 TeamSlotItem
  allySlot: 1,
  enemySlot: 2,
  workingPools: {
    ally: emptyPools(),
    enemy: emptyPools(),
  },
  dirty: {
    ally: false,
    enemy: false,
  },
  selectedTarget: { kind: "pick", side: "ally", role: "MID" },
  selectedLane: "MID",
  swapSource: null, // { side, role } | null
  paletteFilter: "ALL", // "ALL" | "TOP" | "JG" | "MID" | "BOT" | "SUP"
  paletteQuery: "",
  // ドラッグ＆ドロップ状態
  // sourceKind: "gallery" | "pick-chip" | "pick-role" | "ban"
  drag: null,
  strategyTimerId: null,
};

const dom = {
  sideSwitch: document.getElementById("draft-side-switch"),
  btnSwapSides: document.getElementById("btn-swap-sides"),
  myRoleTabs: document.getElementById("draft-my-role-tabs"),
  syncStatus: document.getElementById("draft-sync-status"),
  btnReset: document.getElementById("btn-draft-reset"),
  swapBanner: document.getElementById("draft-swap-banner"),
  // BAN
  allyBanCount: document.getElementById("ally-ban-count"),
  enemyBanCount: document.getElementById("enemy-ban-count"),
  allyBansRow: document.getElementById("draft-ally-bans"),
  enemyBansRow: document.getElementById("draft-enemy-bans"),
  // 自軍・敵軍ボード
  allyColTitle: document.getElementById("draft-ally-col-title"),
  enemyColTitle: document.getElementById("draft-enemy-col-title"),
  btnSaveAllySlot: document.getElementById("btn-save-ally-slot"),
  btnSaveEnemySlot: document.getElementById("btn-save-enemy-slot"),
  allySlotRadios: document.getElementById("ally-slot-radios"),
  enemySlotRadios: document.getElementById("enemy-slot-radios"),
  allySlots: document.getElementById("draft-ally-slots"),
  enemySlots: document.getElementById("draft-enemy-slots"),
  // 画面下: 選択レーン持ちチャンプ ＋ 全チャンピオン一覧
  palettePane: document.getElementById("draft-palette-pane"),
  activeSlotBadge: document.getElementById("draft-active-slot-badge"),
  selectedLanePoolLabel: document.getElementById("selected-lane-pool-label"),
  selectedLanePoolChips: document.getElementById("selected-lane-pool-chips"),
  btnClearSlot: document.getElementById("btn-clear-selected-slot"),
  paletteRoleFilters: document.getElementById("palette-role-filters"),
  searchInput: document.getElementById("draft-champ-search"),
  paletteCountLabel: document.getElementById("palette-count-label"),
  paletteTrashBanner: document.getElementById("palette-trash-banner"),
  champPalette: document.getElementById("draft-champ-palette"),
  // 戦略パネル
  localInsights: document.getElementById("draft-local-insights"),
  strategyWebSearch: document.getElementById("strategy-web-search"),
  strategyForceRefresh: document.getElementById("strategy-force-refresh"),
  btnGenerateStrategy: document.getElementById("btn-generate-strategy"),
  aiStrategyArea: document.getElementById("draft-ai-strategy"),
};

function applyThemeFromStorage() {
  try {
    const raw = JSON.parse(localStorage.getItem(UI_STORAGE_KEY) || "null");
    if (raw) {
      document.documentElement.dataset.theme = raw.theme || "hextech";
      document.documentElement.dataset.density = raw.density || "comfortable";
      document.documentElement.dataset.font = raw.font_size || "md";
    }
  } catch {
    // 無視
  }
}

function getChampionSummary(cid) {
  const key = String(cid || "").toLowerCase();
  return (
    state.championMap.get(key) || {
      id: key,
      ddragon_id: key.charAt(0).toUpperCase() + key.slice(1),
      name_ja: key,
      roles: [],
      icon_url: `https://ddragon.leagueoflegends.com/cdn/${state.latestPatch || "16.19.1"}/img/champion/${key.charAt(0).toUpperCase() + key.slice(1)}.png`,
    }
  );
}

function getSlotData(slotNum) {
  return state.slots.find((s) => s.slot === slotNum) || null;
}

function getAllBannedSet() {
  if (!state.draft) return new Set();
  return new Set([...(state.draft.ally_bans || []), ...(state.draft.enemy_bans || [])]);
}

function getPrimaryPicksFromPools(pools) {
  const banned = getAllBannedSet();
  const picks = {};
  for (const r of ROLES) {
    const list = pools[r] || [];
    picks[r] = list.find((c) => !banned.has(c)) || list[0] || null;
  }
  return picks;
}

function showStatusFlash(msg) {
  dom.syncStatus.textContent = msg;
  setTimeout(() => {
    dom.syncStatus.textContent = "✅ メイン画面と自動同期";
  }, 1800);
}

function notifyDraftUpdated(draft) {
  state.draft = draft;
  if (syncChannel) {
    syncChannel.postMessage({ type: "draft_updated", draft });
  }
  try {
    localStorage.setItem("lol_coach_draft_ping", String(Date.now()));
  } catch {
    // 無視
  }
}

async function saveDraftPatch(patch) {
  const updated = await apiJson("/api/draft", {
    method: "PUT",
    body: JSON.stringify(patch),
  });
  notifyDraftUpdated(updated);
  renderAll();
}

/* --- 1〜10 チームスロット切替 & 明示的「保存」 --- */

async function selectTeamSlot(side, slotNum) {
  const currentNum = side === "ally" ? state.allySlot : state.enemySlot;
  if (currentNum === slotNum) return;

  if (state.dirty[side]) {
    const ok = window.confirm(
      `チーム${currentNum} に未保存の変更があります。保存せずにチーム${slotNum} へ切り替えますか？`
    );
    if (!ok) {
      renderSlotRadios();
      return;
    }
  }

  if (side === "ally") {
    state.allySlot = slotNum;
  } else {
    state.enemySlot = slotNum;
  }

  const slotItem = getSlotData(slotNum);
  state.workingPools[side] = clonePools(slotItem?.role_pools);
  state.dirty[side] = false;

  const updated = await apiJson("/api/draft/apply-team", {
    method: "POST",
    body: JSON.stringify({
      side,
      team_id: `slot_${slotNum}`,
      fill_picks: true,
    }),
  });
  notifyDraftUpdated(updated);
  renderAll();
}

async function saveTeamSlot(side) {
  const slotNum = side === "ally" ? state.allySlot : state.enemySlot;
  const pools = clonePools(state.workingPools[side]);

  const savedItem = await apiJson(`/api/teams/slots/${slotNum}`, {
    method: "PUT",
    body: JSON.stringify({ role_pools: pools }),
  });

  // スロット一覧キャッシュを更新
  const idx = state.slots.findIndex((s) => s.slot === slotNum);
  if (idx >= 0) {
    state.slots[idx] = savedItem;
  } else {
    state.slots.push(savedItem);
  }
  state.workingPools[side] = clonePools(savedItem.role_pools);
  state.dirty[side] = false;

  // 反対側も同じ番号を選んでいた場合は、反対側が未編集なら同期反映
  const otherSide = side === "ally" ? "enemy" : "ally";
  const otherNum = otherSide === "ally" ? state.allySlot : state.enemySlot;
  if (otherNum === slotNum && !state.dirty[otherSide]) {
    state.workingPools[otherSide] = clonePools(savedItem.role_pools);
  }

  // メイン画面との同期＆ドラフトDBの主力枠・紐付けチームIDを更新
  const patch = {
    [side === "ally" ? "ally_team_id" : "enemy_team_id"]: `slot_${slotNum}`,
    [side]: getPrimaryPicksFromPools(state.workingPools[side]),
  };
  if (otherNum === slotNum && !state.dirty[otherSide]) {
    patch[otherSide] = getPrimaryPicksFromPools(state.workingPools[otherSide]);
  }
  await saveDraftPatch(patch);
  showStatusFlash(`💾 チーム${slotNum}を保存しました`);
}

/* --- Working Pool Mutations (保存ボタン押下まではローカル編集中として保持) --- */

function addChampToWorkingRole(side, role, cid, { promoteIfExists = false } = {}) {
  const clean = String(cid || "").trim().toLowerCase();
  if (!clean) return;
  const list = [...(state.workingPools[side][role] || [])];
  const existingIdx = list.indexOf(clean);
  if (existingIdx >= 0) {
    if (promoteIfExists && existingIdx > 0) {
      list.splice(existingIdx, 1);
      list.unshift(clean);
      state.workingPools[side][role] = list;
      state.dirty[side] = true;
      renderAll();
    }
    return;
  }
  if (list.length >= MAX_ROLE_POOL) {
    showStatusFlash(`⚠️ ${role} は最大${MAX_ROLE_POOL}体まで登録できます`);
    return;
  }
  list.push(clean);
  state.workingPools[side][role] = list;
  state.dirty[side] = true;
  renderAll();
}

function removeChampFromWorkingRole(side, role, cid) {
  const list = state.workingPools[side][role] || [];
  const next = list.filter((x) => x !== cid);
  if (next.length !== list.length) {
    state.workingPools[side][role] = next;
    state.dirty[side] = true;
    renderAll();
  }
}

function clearWorkingRole(side, role) {
  if ((state.workingPools[side][role] || []).length === 0) return;
  state.workingPools[side][role] = [];
  state.dirty[side] = true;
  renderAll();
}

function promoteChampInWorkingRole(side, role, cid) {
  const list = [...(state.workingPools[side][role] || [])];
  const idx = list.indexOf(cid);
  if (idx <= 0) return;
  list.splice(idx, 1);
  list.unshift(cid);
  state.workingPools[side][role] = list;
  state.dirty[side] = true;
  renderAll();
}

function swapWorkingRoles(side, roleA, roleB) {
  if (roleA === roleB) return;
  const tmp = state.workingPools[side][roleA];
  state.workingPools[side][roleA] = state.workingPools[side][roleB];
  state.workingPools[side][roleB] = tmp;
  state.dirty[side] = true;
  renderAll();
}

/* --- Target Selection & BAN Mutations --- */

function selectTarget(target) {
  state.selectedTarget = target;
  if (target.kind === "pick" && target.role) {
    state.selectedLane = target.role;
  }
  renderAll();
}

async function assignChampionToTarget(cid, target) {
  if (!cid || !target) return;
  const clean = cid.toLowerCase();

  if (target.kind === "pick") {
    addChampToWorkingRole(target.side, target.role, clean, { promoteIfExists: true });
    return;
  }

  // BAN 枠へ配置
  if (!state.draft) return;
  const banKey = target.side === "ally" ? "ally_bans" : "enemy_bans";
  const list = [...(state.draft[banKey] || [])];
  const existingIdx = list.indexOf(clean);
  if (existingIdx >= 0) {
    list.splice(existingIdx, 1);
  }
  if (target.index < list.length) {
    list[target.index] = clean;
  } else {
    list.push(clean);
  }
  await saveDraftPatch({ [banKey]: list.slice(0, MAX_BANS) });
  const nextIdx = Math.min(list.length, MAX_BANS - 1);
  state.selectedTarget = { kind: "ban", side: target.side, index: nextIdx };
  renderAll();
}

async function clearSelectedTarget() {
  const t = state.selectedTarget;
  if (t.kind === "pick") {
    clearWorkingRole(t.side, t.role);
  } else {
    await removeBanAt(t.side, t.index);
  }
}

async function addQuickBan(side, cid) {
  if (!state.draft || !cid) return;
  const banKey = side === "ally" ? "ally_bans" : "enemy_bans";
  const list = [...(state.draft[banKey] || [])];
  const clean = cid.toLowerCase();
  if (list.includes(clean)) return;
  if (list.length >= MAX_BANS) {
    window.alert(
      `${side === "ally" ? "自チーム" : "敵チーム"}のBANは最大5枠です。既存のBANを枠外へドラッグして解除してください。`
    );
    return;
  }
  list.push(clean);
  await saveDraftPatch({ [banKey]: list });
}

async function removeBanAt(side, index) {
  if (!state.draft) return;
  const banKey = side === "ally" ? "ally_bans" : "enemy_bans";
  const list = [...(state.draft[banKey] || [])];
  if (index >= 0 && index < list.length) {
    list.splice(index, 1);
    await saveDraftPatch({ [banKey]: list });
  }
}

function handleSwapClick(side, role) {
  if (!state.swapSource) {
    state.swapSource = { side, role };
    renderAll();
    return;
  }
  if (state.swapSource.side === side && state.swapSource.role === role) {
    state.swapSource = null;
    renderAll();
    return;
  }
  if (state.swapSource.side !== side) {
    state.swapSource = { side, role };
    renderAll();
    return;
  }
  swapWorkingRoles(side, state.swapSource.role, role);
  state.swapSource = null;
  renderAll();
}

/* --- Drag & Drop Engine (配置 / 移動・入替 / 枠外ドラッグ削除) --- */

function setSlotDragVisual(active) {
  document.body.classList.toggle("dragging-from-slot", active);
  dom.paletteTrashBanner.classList.toggle("hidden", !active);
  if (!active) {
    document.querySelectorAll(".drag-over").forEach((n) => n.classList.remove("drag-over"));
    dom.palettePane.classList.remove("trash-hover");
  }
}

async function finishDragEnd() {
  const drag = state.drag;
  state.drag = null;
  setSlotDragVisual(false);
  if (!drag || drag.droppedOnTarget) return;

  // レーン枠・チップ・BAN枠から枠外へドラッグして離したら削除
  if (drag.sourceKind === "pick-chip" && drag.side && drag.role && drag.cid) {
    removeChampFromWorkingRole(drag.side, drag.role, drag.cid);
  } else if (drag.sourceKind === "pick-role" && drag.side && drag.role) {
    // 枠本体のドラッグ外出し → 先頭（主力）または全枠を削除（1体なら空、複数なら主力を削除）
    if (drag.cid) {
      removeChampFromWorkingRole(drag.side, drag.role, drag.cid);
    } else {
      clearWorkingRole(drag.side, drag.role);
    }
  } else if (drag.sourceKind === "ban" && drag.side && typeof drag.index === "number") {
    await removeBanAt(drag.side, drag.index);
  }
}

async function handleDropOnPickSlot(targetSide, targetRole, ev) {
  ev.preventDefault();
  const drag = state.drag;
  const fallbackCid = ev.dataTransfer?.getData("text/plain")?.trim().toLowerCase();
  const cid = drag?.cid || fallbackCid;
  if (!cid) return;

  if (drag) drag.droppedOnTarget = true;
  setSlotDragVisual(false);

  if (drag?.sourceKind === "pick-role") {
    if (drag.side === targetSide && drag.role === targetRole) return;
    if (drag.side === targetSide) {
      swapWorkingRoles(targetSide, drag.role, targetRole);
      return;
    }
    // 相手側へ移動
    addChampToWorkingRole(targetSide, targetRole, cid, { promoteIfExists: true });
    removeChampFromWorkingRole(drag.side, drag.role, cid);
    return;
  }

  if (drag?.sourceKind === "pick-chip") {
    if (drag.side === targetSide && drag.role === targetRole) return;
    addChampToWorkingRole(targetSide, targetRole, cid);
    removeChampFromWorkingRole(drag.side, drag.role, cid);
    return;
  }

  if (drag?.sourceKind === "ban") {
    await removeBanAt(drag.side, drag.index);
    addChampToWorkingRole(targetSide, targetRole, cid, { promoteIfExists: true });
    return;
  }

  // 一覧パレット or 持ちチャンプ帯からのドロップ → 追加
  addChampToWorkingRole(targetSide, targetRole, cid);
}

async function handleDropOnBanSlot(targetSide, targetIndex, ev) {
  ev.preventDefault();
  const drag = state.drag;
  const fallbackCid = ev.dataTransfer?.getData("text/plain")?.trim().toLowerCase();
  const cid = drag?.cid || fallbackCid;
  if (!cid || !state.draft) return;

  if (drag) drag.droppedOnTarget = true;
  setSlotDragVisual(false);

  const targetKey = targetSide === "ally" ? "ally_bans" : "enemy_bans";

  if (drag?.sourceKind === "ban") {
    if (drag.side === targetSide && drag.index === targetIndex) return;
    const srcKey = drag.side === "ally" ? "ally_bans" : "enemy_bans";
    if (srcKey === targetKey) {
      const list = [...(state.draft[targetKey] || [])];
      const [moved] = list.splice(drag.index, 1);
      if (moved) {
        list.splice(Math.min(targetIndex, list.length), 0, moved);
        await saveDraftPatch({ [targetKey]: list.slice(0, MAX_BANS) });
      }
      return;
    }
    const srcList = [...(state.draft[srcKey] || [])];
    srcList.splice(drag.index, 1);
    const dstList = [...(state.draft[targetKey] || [])].filter((x) => x !== cid);
    if (targetIndex < dstList.length) dstList[targetIndex] = cid;
    else dstList.push(cid);
    await saveDraftPatch({ [srcKey]: srcList, [targetKey]: dstList.slice(0, MAX_BANS) });
    return;
  }

  if (drag?.sourceKind === "pick-chip" || drag?.sourceKind === "pick-role") {
    removeChampFromWorkingRole(drag.side, drag.role, cid);
  }

  await assignChampionToTarget(cid, { kind: "ban", side: targetSide, index: targetIndex });
}

/* --- 0トークン即時BAN影響分析（編集中のワーキングプールにリアルタイム追従） --- */

function computeLiveInsights() {
  const banned = getAllBannedSet();
  const allyPools = state.workingPools.ally;
  const enemyPools = state.workingPools.enemy;
  const allyLocked = new Set(ROLES.map((r) => (allyPools[r] || []).find((c) => !banned.has(c))).filter(Boolean));

  const predictions = [];
  const targetBans = [];
  const enemyBanThreats = [];

  for (const role of ROLES) {
    const pool = enemyPools[role] || [];
    const primary = pool[0] || null;
    const primaryBanned = Boolean(primary && banned.has(primary));
    const available = pool.filter((c) => !banned.has(c) && !allyLocked.has(c));
    const poolDepleted = pool.length > 0 && available.length === 0;

    let note = "";
    if (primaryBanned && primary) {
      const pName = getChampionSummary(primary).name_ja;
      if (available.length > 0) {
        const alts = available.slice(0, 3).map((c) => getChampionSummary(c).name_ja).join(" / ");
        note = `主力 ${pName} をBAN済 → 代替Pick予想: ${alts}`;
      } else {
        note = `主力 ${pName} を含むプール全BAN（大幅有利）`;
      }
    } else if (available.length > 0) {
      const names = available.slice(0, 3).map((c) => getChampionSummary(c).name_ja).join(" / ");
      note = `本命予想: ${names}`;
    } else if (pool.length > 0) {
      note = "プール候補がすべてBAN/自軍確保済み";
    } else {
      note = "敵チームの編成未入力";
    }

    predictions.push({
      role,
      primary_pick: primary,
      primary_banned: primaryBanned,
      predicted_candidates: available.slice(0, 3),
      pool_depleted: poolDepleted,
      note,
    });

    if (available.length > 0 && available.length <= 2) {
      const topName = getChampionSummary(available[0]).name_ja;
      if (available.length === 1) {
        targetBans.push({
          cid: available[0],
          text: `${role} ${topName}（残りプール1体・BANで完全枯渇）`,
        });
      } else {
        const altName = getChampionSummary(available[1]).name_ja;
        targetBans.push({
          cid: available[0],
          text: `${role} ${topName}（BANすると ${altName} のみへ絞れる）`,
        });
      }
    }

    const allyAvail = (allyPools[role] || []).filter((c) => !banned.has(c));
    if (allyAvail.length > 0 && allyAvail.length <= 2) {
      const topName = getChampionSummary(allyAvail[0]).name_ja;
      enemyBanThreats.push(`自軍${role} ${topName}（残り${allyAvail.length}体・被BAN警戒）`);
    }
  }

  const allyAll = new Set(ROLES.flatMap((r) => allyPools[r] || []).filter((c) => !banned.has(c)));
  const enemyAll = new Set(ROLES.flatMap((r) => enemyPools[r] || []).filter((c) => !banned.has(c)));
  const contested = [...allyAll].filter((c) => enemyAll.has(c)).sort();

  return {
    ally_team_name: `チーム${state.allySlot}`,
    enemy_team_name: `チーム${state.enemySlot}`,
    enemy_pick_predictions: predictions,
    target_ban_suggestions: targetBans.slice(0, 5),
    enemy_ban_threats: enemyBanThreats.slice(0, 5),
    contested_champions: contested.slice(0, 8),
  };
}

/* --- Rendering --- */

function renderSlotRadios() {
  const buildGroup = (container, side, selectedNum) => {
    container.innerHTML = "";
    for (let num = 1; num <= MAX_SLOTS; num++) {
      const slotItem = getSlotData(num);
      const hasData = Boolean(slotItem?.has_data);
      const label = el(
        "label",
        `slot-radio-pill${num === selectedNum ? " active" : ""}${hasData ? " has-data" : ""}`
      );
      label.title = hasData ? `チーム${num}（登録あり）` : `チーム${num}（未登録）`;

      const input = document.createElement("input");
      input.type = "radio";
      input.name = `${side}-team-slot`;
      input.value = String(num);
      input.checked = num === selectedNum;
      input.addEventListener("change", () => selectTeamSlot(side, num));

      label.appendChild(input);
      label.appendChild(el("span", "slot-radio-num", String(num)));
      if (hasData) {
        label.appendChild(el("span", "slot-data-dot"));
      }
      container.appendChild(label);
    }
  };

  buildGroup(dom.allySlotRadios, "ally", state.allySlot);
  buildGroup(dom.enemySlotRadios, "enemy", state.enemySlot);

  const updateSaveBtn = (btn, slotNum, isDirty) => {
    btn.textContent = isDirty ? `💾 チーム${slotNum}を保存 ●` : `💾 チーム${slotNum}を保存`;
    btn.classList.toggle("is-dirty", isDirty);
  };
  updateSaveBtn(dom.btnSaveAllySlot, state.allySlot, state.dirty.ally);
  updateSaveBtn(dom.btnSaveEnemySlot, state.enemySlot, state.dirty.enemy);
}

function renderHeaderAndMeta() {
  if (!state.draft) return;
  const isBlue = state.draft.ally_side !== "red";
  dom.sideSwitch.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.side === (isBlue ? "blue" : "red"));
  });

  dom.allyColTitle.textContent = `🔵 自チーム (チーム${state.allySlot} / ${isBlue ? "Blue 先攻" : "Red 後攻"})`;
  dom.enemyColTitle.textContent = `🔴 敵チーム (チーム${state.enemySlot} / ${isBlue ? "Red 後攻" : "Blue 先攻"})`;

  dom.myRoleTabs.querySelectorAll(".role-tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.role === state.draft.my_role);
  });

  const t = state.selectedTarget;
  if (t.kind === "pick") {
    const sideLabel = t.side === "ally" ? "🔵 自チーム" : "🔴 敵チーム";
    dom.activeSlotBadge.textContent = `選択中: ${sideLabel} ${t.role}`;
  } else {
    const sideLabel = t.side === "ally" ? "🚫 自チーム BAN" : "🚫 敵チーム BAN";
    dom.activeSlotBadge.textContent = `選択中: ${sideLabel} #${t.index + 1}`;
  }

  if (state.swapSource) {
    const sideLabel = state.swapSource.side === "ally" ? "🔵 自チーム" : "🔴 敵チーム";
    dom.swapBanner.textContent = `⇅ ロール入替モード: ${sideLabel} ${state.swapSource.role} と入れ替えるロールの「⇅」をクリック`;
    dom.swapBanner.classList.remove("hidden");
  } else {
    dom.swapBanner.classList.add("hidden");
  }

  renderSlotRadios();
}

function renderBanBar() {
  if (!state.draft) return;
  const renderSideBans = (container, countEl, side) => {
    container.innerHTML = "";
    const bans = (side === "ally" ? state.draft.ally_bans : state.draft.enemy_bans) || [];
    countEl.textContent = `${bans.length}/${MAX_BANS}`;

    for (let i = 0; i < MAX_BANS; i++) {
      const cid = bans[i] || null;
      const isSelected =
        state.selectedTarget.kind === "ban" &&
        state.selectedTarget.side === side &&
        state.selectedTarget.index === i;

      const slot = el("div", `ban-slot${cid ? " filled" : " empty"}${isSelected ? " selected" : ""}`);
      slot.addEventListener("click", () => selectTarget({ kind: "ban", side, index: i }));

      slot.addEventListener("dragover", (ev) => {
        ev.preventDefault();
        slot.classList.add("drag-over");
      });
      slot.addEventListener("dragleave", () => slot.classList.remove("drag-over"));
      slot.addEventListener("drop", (ev) => {
        slot.classList.remove("drag-over");
        handleDropOnBanSlot(side, i, ev);
      });

      if (cid) {
        const info = getChampionSummary(cid);
        slot.draggable = true;
        slot.title = `${info.name_ja} — 枠の外へドラッグしてBAN解除`;
        slot.addEventListener("dragstart", (ev) => {
          state.drag = { sourceKind: "ban", cid, side, index: i, droppedOnTarget: false };
          ev.dataTransfer.effectAllowed = "move";
          ev.dataTransfer.setData("text/plain", cid);
          slot.classList.add("is-dragging");
          setSlotDragVisual(true);
        });
        slot.addEventListener("dragend", () => {
          slot.classList.remove("is-dragging");
          finishDragEnd();
        });

        const img = el("img");
        img.src = info.icon_url;
        img.alt = info.name_ja;
        img.draggable = false;
        slot.appendChild(img);
        slot.appendChild(el("span", "ban-champ-name", info.name_ja));
        const rm = el("button", "ban-remove-btn", "×");
        rm.type = "button";
        rm.title = "BAN解除";
        rm.addEventListener("click", (ev) => {
          ev.stopPropagation();
          removeBanAt(side, i);
        });
        slot.appendChild(rm);
      } else {
        slot.appendChild(el("span", "ban-placeholder", `BAN ${i + 1}`));
      }
      container.appendChild(slot);
    }
  };

  renderSideBans(dom.allyBansRow, dom.allyBanCount, "ally");
  renderSideBans(dom.enemyBansRow, dom.enemyBanCount, "enemy");
}

function renderDraftBoard(liveInsights) {
  const bannedSet = getAllBannedSet();
  const predMap = new Map((liveInsights?.enemy_pick_predictions || []).map((p) => [p.role, p]));

  const renderColumn = (container, side) => {
    container.innerHTML = "";
    const pools = state.workingPools[side];

    for (const role of ROLES) {
      const roleList = pools[role] || [];
      const primaryCid = roleList[0] || null;
      const isPrimaryBanned = Boolean(primaryCid && bannedSet.has(primaryCid));
      const isSelected =
        state.selectedTarget.kind === "pick" &&
        state.selectedTarget.side === side &&
        state.selectedTarget.role === role;
      const isSwapSrc = state.swapSource?.side === side && state.swapSource?.role === role;
      const pred = side === "enemy" ? predMap.get(role) : null;

      const card = el(
        "div",
        `draft-slot-card${isSelected ? " selected" : ""}${isSwapSrc ? " swap-source" : ""}${isPrimaryBanned ? " pick-is-banned" : ""}`
      );
      card.addEventListener("click", () => selectTarget({ kind: "pick", side, role }));

      card.addEventListener("dragover", (ev) => {
        ev.preventDefault();
        card.classList.add("drag-over");
      });
      card.addEventListener("dragleave", (ev) => {
        if (!card.contains(ev.relatedTarget)) {
          card.classList.remove("drag-over");
        }
      });
      card.addEventListener("drop", (ev) => {
        card.classList.remove("drag-over");
        handleDropOnPickSlot(side, role, ev);
      });

      if (primaryCid) {
        card.draggable = true;
        card.title = "同チーム別ロールへドラッグで入替 ／ 枠の外へドラッグして削除";
        card.addEventListener("dragstart", (ev) => {
          state.drag = {
            sourceKind: "pick-role",
            cid: primaryCid,
            side,
            role,
            droppedOnTarget: false,
          };
          ev.dataTransfer.effectAllowed = "move";
          ev.dataTransfer.setData("text/plain", primaryCid);
          card.classList.add("is-dragging");
          setSlotDragVisual(true);
        });
        card.addEventListener("dragend", () => {
          card.classList.remove("is-dragging");
          finishDragEnd();
        });
      }

      const topRow = el("div", "draft-slot-top");
      topRow.appendChild(el("span", "draft-slot-role", role));

      const body = el("div", "draft-slot-champ");
      if (primaryCid) {
        const info = getChampionSummary(primaryCid);
        const img = el("img");
        img.src = info.icon_url;
        img.alt = info.name_ja;
        img.draggable = false;
        body.appendChild(img);
        const meta = el("div", "draft-champ-meta");
        meta.appendChild(
          el("div", "draft-champ-name", isPrimaryBanned ? `★ ${info.name_ja} ⚠️BAN済` : `★ ${info.name_ja}`)
        );
        meta.appendChild(
          el("div", "draft-champ-id", `${info.ddragon_id}（登録 ${roleList.length}/${MAX_ROLE_POOL}体）`)
        );
        body.appendChild(meta);
      } else {
        body.appendChild(el("span", "hero-subtitle", "下の一覧からドロップして配置（最大5体）"));
      }
      topRow.appendChild(body);

      const actions = el("div", "draft-slot-actions");
      const swapBtn = el("button", `btn-wrap-toggle${isSwapSrc ? " active" : ""}`, "⇅");
      swapBtn.type = "button";
      swapBtn.title = "同チームの他ロールと入替";
      swapBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        handleSwapClick(side, role);
      });
      actions.appendChild(swapBtn);

      if (roleList.length > 0) {
        const clearBtn = el("button", "btn-icon", "×");
        clearBtn.type = "button";
        clearBtn.title = "このレーンの登録を空にする";
        clearBtn.addEventListener("click", (ev) => {
          ev.stopPropagation();
          clearWorkingRole(side, role);
        });
        actions.appendChild(clearBtn);
      }
      topRow.appendChild(actions);
      card.appendChild(topRow);

      // レーン内プールチップ（最大5体：クリックで★主力切替・ドラッグで移動/枠外削除）
      if (roleList.length > 0) {
        const poolRow = el("div", "slot-pool-row");
        roleList.forEach((poolCid, idx) => {
          const pInfo = getChampionSummary(poolCid);
          const pBanned = bannedSet.has(poolCid);
          const chip = el(
            "span",
            `slot-pool-pill${idx === 0 ? " active" : ""}${pBanned ? " banned" : ""}`
          );
          chip.draggable = true;
          chip.title =
            idx === 0
              ? `${pInfo.name_ja}（★主力）— 枠外へドラッグで削除`
              : `${pInfo.name_ja} — クリックで★主力へ昇格 ／ 枠外へドラッグで削除`;

          chip.addEventListener("dragstart", (ev) => {
            ev.stopPropagation();
            state.drag = {
              sourceKind: "pick-chip",
              cid: poolCid,
              side,
              role,
              droppedOnTarget: false,
            };
            ev.dataTransfer.effectAllowed = "move";
            ev.dataTransfer.setData("text/plain", poolCid);
            chip.classList.add("is-dragging");
            setSlotDragVisual(true);
          });
          chip.addEventListener("dragend", (ev) => {
            ev.stopPropagation();
            chip.classList.remove("is-dragging");
            finishDragEnd();
          });
          chip.addEventListener("click", (ev) => {
            ev.stopPropagation();
            promoteChampInWorkingRole(side, role, poolCid);
          });

          const cImg = el("img", "slot-pool-mini-icon");
          cImg.src = pInfo.icon_url;
          cImg.alt = pInfo.name_ja;
          cImg.draggable = false;
          chip.appendChild(cImg);
          chip.appendChild(el("span", "", idx === 0 ? `★${pInfo.name_ja}` : pInfo.name_ja));

          const rm = el("button", "slot-pool-rm", "×");
          rm.type = "button";
          rm.title = "このチャンピオンを削除";
          rm.addEventListener("click", (ev) => {
            ev.stopPropagation();
            removeChampFromWorkingRole(side, role, poolCid);
          });
          chip.appendChild(rm);
          poolRow.appendChild(chip);
        });
        card.appendChild(poolRow);
      }

      if (pred && (pred.primary_banned || pred.pool_depleted)) {
        card.appendChild(
          el("div", `slot-pred-line${pred.pool_depleted ? " depleted" : ""}`, `⚡ ${pred.note}`)
        );
      }

      container.appendChild(card);
    }
  };

  renderColumn(dom.allySlots, "ally");
  renderColumn(dom.enemySlots, "enemy");
}

function renderSelectedLanePool() {
  const lane = state.selectedLane || "MID";
  dom.selectedLanePoolLabel.textContent = `🛡️ ${lane} の持ちチャンプ（ドラッグ＆クリックで配置）:`;
  dom.selectedLanePoolChips.innerHTML = "";

  const pool = state.profile?.role_pools?.[lane] || [];
  const bannedSet = getAllBannedSet();

  if (pool.length === 0) {
    dom.selectedLanePoolChips.appendChild(
      el("span", "hero-subtitle", `${lane} の持ちチャンプは未登録です（下の全チャンピオン一覧から配置できます）`)
    );
    return;
  }

  for (const cid of pool) {
    const info = getChampionSummary(cid);
    const isBanned = bannedSet.has(cid);
    const chip = el("div", `champ-chip${isBanned ? " is-banned-chip" : ""}`);
    chip.draggable = true;
    chip.title = `${info.name_ja} — 上の枠へドラッグまたはクリックで追加`;

    const img = el("img");
    img.src = info.icon_url;
    img.alt = info.name_ja;
    img.draggable = false;
    chip.appendChild(img);
    chip.appendChild(el("span", "", isBanned ? `${info.name_ja} (BAN)` : info.name_ja));

    chip.addEventListener("dragstart", (ev) => {
      state.drag = { sourceKind: "gallery", cid, droppedOnTarget: false };
      ev.dataTransfer.effectAllowed = "copy";
      ev.dataTransfer.setData("text/plain", cid);
      chip.classList.add("is-dragging");
    });
    chip.addEventListener("dragend", () => {
      chip.classList.remove("is-dragging");
      finishDragEnd();
    });
    chip.addEventListener("click", () => assignChampionToTarget(cid, state.selectedTarget));
    dom.selectedLanePoolChips.appendChild(chip);
  }
}

function getFilteredPaletteChampions() {
  const q = state.paletteQuery.trim().toLowerCase();
  let list = state.champions;

  if (state.paletteFilter !== "ALL") {
    const role = state.paletteFilter;
    list = list.filter((c) => Array.isArray(c.roles) && c.roles.includes(role));
  }

  if (q) {
    list = list.filter(
      (c) =>
        c.name_ja.toLowerCase().includes(q) ||
        c.ddragon_id.toLowerCase().includes(q) ||
        c.id.includes(q)
    );
  }
  return list;
}

function renderChampPalette() {
  dom.paletteRoleFilters.querySelectorAll(".palette-filter-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.filter === state.paletteFilter);
  });

  const allySet = new Set(ROLES.flatMap((r) => state.workingPools.ally[r] || []));
  const enemySet = new Set(ROLES.flatMap((r) => state.workingPools.enemy[r] || []));
  const bannedSet = getAllBannedSet();
  const champs = getFilteredPaletteChampions();

  dom.paletteCountLabel.textContent = `${champs.length}体表示`;
  dom.champPalette.innerHTML = "";

  if (champs.length === 0) {
    dom.champPalette.appendChild(
      el("div", "empty-card", "該当するチャンピオンが見つかりません（＊フィルタに戻してお試しください）")
    );
    return;
  }

  for (const c of champs) {
    const isBanned = bannedSet.has(c.id);
    const isAlly = allySet.has(c.id);
    const isEnemy = enemySet.has(c.id);
    const cls = [
      "palette-tile",
      isBanned ? "is-banned" : "",
      isAlly ? "is-ally-picked" : "",
      isEnemy ? "is-enemy-picked" : "",
    ]
      .filter(Boolean)
      .join(" ");

    const tile = el("div", cls);
    tile.draggable = true;
    tile.title = `${c.name_ja} (${c.ddragon_id}) — 枠へドラッグまたはクリックで追加`;

    const imgWrap = el("div", "palette-tile-img-wrap");
    const img = el("img");
    img.src = c.icon_url;
    img.alt = c.name_ja;
    img.loading = "lazy";
    img.draggable = false;
    imgWrap.appendChild(img);

    if (isBanned) {
      imgWrap.appendChild(el("span", "palette-state-tag ban-tag", "BAN"));
    } else if (isAlly && isEnemy) {
      imgWrap.appendChild(el("span", "palette-state-tag both-tag", "両軍"));
    } else if (isAlly) {
      imgWrap.appendChild(el("span", "palette-state-tag ally-tag", "自軍"));
    } else if (isEnemy) {
      imgWrap.appendChild(el("span", "palette-state-tag enemy-tag", "敵軍"));
    }
    tile.appendChild(imgWrap);
    tile.appendChild(el("span", "palette-tile-name", c.name_ja));

    tile.addEventListener("dragstart", (ev) => {
      state.drag = { sourceKind: "gallery", cid: c.id, droppedOnTarget: false };
      ev.dataTransfer.effectAllowed = "copy";
      ev.dataTransfer.setData("text/plain", c.id);
      tile.classList.add("is-dragging");
    });
    tile.addEventListener("dragend", () => {
      tile.classList.remove("is-dragging");
      finishDragEnd();
    });
    tile.addEventListener("click", () => assignChampionToTarget(c.id, state.selectedTarget));

    dom.champPalette.appendChild(tile);
  }
}

function renderLocalInsights(ins) {
  dom.localInsights.innerHTML = "";
  if (!ins) return;

  const predCard = el("div", "insight-card");
  predCard.appendChild(el("h4", "", `🎯 BAN連動・敵${ins.enemy_team_name} Pick予想（0トークン）`));
  const predList = el("ul", "insight-list");
  for (const p of ins.enemy_pick_predictions || []) {
    const li = el("li", p.primary_banned || p.pool_depleted ? "insight-alert" : "");
    li.appendChild(el("strong", "insight-role", `${p.role}: `));
    li.appendChild(document.createTextNode(p.note));
    predList.appendChild(li);
  }
  predCard.appendChild(predList);
  dom.localInsights.appendChild(predCard);

  const tactCard = el("div", "insight-card");
  tactCard.appendChild(el("h4", "", "🚫 ターゲットBAN候補・奪い合い・警戒（0トークン）"));

  if ((ins.target_ban_suggestions || []).length > 0) {
    tactCard.appendChild(el("div", "insight-subhead", "敵の狭いロールへのターゲットBAN候補"));
    const ul = el("ul", "insight-list");
    for (const s of ins.target_ban_suggestions) {
      const li = el("li");
      li.appendChild(document.createTextNode(`${s.text} `));
      const banBtn = el("button", "mini-ban-btn", "🚫BAN試す");
      banBtn.type = "button";
      banBtn.addEventListener("click", () => addQuickBan("ally", s.cid));
      li.appendChild(banBtn);
      ul.appendChild(li);
    }
    tactCard.appendChild(ul);
  }

  if ((ins.contested_champions || []).length > 0) {
    tactCard.appendChild(el("div", "insight-subhead", "⚡ 両軍奪い合い（B1/R1優先）"));
    const row = el("div", "tag-list");
    for (const cid of ins.contested_champions) {
      const info = getChampionSummary(cid);
      const btn = el("button", "champ-tag clickable-tag", `${info.name_ja}（BAN試す）`);
      btn.type = "button";
      btn.addEventListener("click", () => addQuickBan("ally", cid));
      row.appendChild(btn);
    }
    tactCard.appendChild(row);
  }

  if ((ins.enemy_ban_threats || []).length > 0) {
    tactCard.appendChild(el("div", "insight-subhead", "🛡️ 自軍の被BAN警戒ポイント"));
    const ul = el("ul", "insight-list");
    for (const s of ins.enemy_ban_threats) {
      ul.appendChild(el("li", "", s));
    }
    tactCard.appendChild(ul);
  }

  if (
    !ins.target_ban_suggestions?.length &&
    !ins.contested_champions?.length &&
    !ins.enemy_ban_threats?.length
  ) {
    tactCard.appendChild(
      el(
        "p",
        "hero-subtitle",
        "自チーム・敵チームの各レーンへチャンピオンを配置すると、ターゲットBAN候補や奪い合いチャンプを0トークンで自動検出します。"
      )
    );
  }
  dom.localInsights.appendChild(tactCard);
}

function renderAll() {
  const liveInsights = computeLiveInsights();
  renderHeaderAndMeta();
  renderBanBar();
  renderDraftBoard(liveInsights);
  renderSelectedLanePool();
  renderChampPalette();
  renderLocalInsights(liveInsights);
}

/* --- AI BAN/Pick Strategy Generation --- */

function showStrategyLoading() {
  if (state.strategyTimerId) {
    clearInterval(state.strategyTimerId);
    state.strategyTimerId = null;
  }
  dom.aiStrategyArea.innerHTML = "";
  const box = el("div", "card loading-strategy-card");
  const head = el("div", "loading-header");
  head.appendChild(el("span", "loading-spinner"));
  head.appendChild(el("span", "loading-label", "Gemini AI でBAN/Pick戦略・敵Pick予想・拡張チャンプを分析中"));
  const elapsed = el("span", "loading-elapsed", "0秒");
  head.appendChild(elapsed);
  box.appendChild(head);
  box.appendChild(el("div", "loading-progress-bar"));
  dom.aiStrategyArea.appendChild(box);

  const startedAt = Date.now();
  state.strategyTimerId = setInterval(() => {
    const sec = Math.floor((Date.now() - startedAt) / 1000);
    elapsed.textContent = `${sec}秒`;
  }, 500);
}

function stopStrategyLoadingTimer() {
  if (state.strategyTimerId) {
    clearInterval(state.strategyTimerId);
    state.strategyTimerId = null;
  }
}

function renderStrategyResult(res) {
  stopStrategyLoadingTimer();
  dom.aiStrategyArea.innerHTML = "";

  if (res.mode === "error" || !res.strategy) {
    const errCard = el("div", "card strategy-error-card");
    errCard.appendChild(el("h4", "", "⚠️ AI戦略提案エラー"));
    errCard.appendChild(el("p", "body-text", res.summary_text || "戦略の生成に失敗しました。"));
    if (res.error_retryable) {
      const retryBtn = el("button", "btn-outline", "🔄 もう一度試す");
      retryBtn.type = "button";
      retryBtn.style.marginTop = "0.6rem";
      retryBtn.addEventListener("click", () => requestAiStrategy());
      errCard.appendChild(retryBtn);
    }
    dom.aiStrategyArea.appendChild(errCard);
    return;
  }

  const st = res.strategy;
  const wrap = el("div", "strategy-result-stack");

  const headCard = el("div", "card accent-cyan");
  const h4 = el("h4");
  h4.appendChild(el("span", "", `🧭 ${st.headline}`));
  const badgeText = res.cache_hit
    ? "♻️ キャッシュ復元 (0トークン)"
    : `✨ AI提案 (${res.tokens_used} トークン)`;
  h4.appendChild(el("span", `mode-badge ${res.cache_hit ? "zero" : "ai"}`, badgeText));
  headCard.appendChild(h4);
  wrap.appendChild(headCard);

  const grid = el("div", "strategy-cards-grid");
  const addListCard = (title, items) => {
    const c = el("div", "card");
    c.appendChild(el("h4", "", title));
    const ul = el("ul", "insight-list");
    for (const item of items || []) {
      ul.appendChild(el("li", "", item));
    }
    if (!items?.length) {
      ul.appendChild(el("li", "hero-subtitle", "特記事項なし"));
    }
    c.appendChild(ul);
    grid.appendChild(c);
  };

  addListCard("👁️ 敵チームのBAN予想", st.enemy_ban_predictions);
  addListCard("🎯 現BANを踏まえた敵のPick予想", st.enemy_pick_predictions);
  addListCard("🚫 自チームの推奨BAN戦略", st.our_ban_strategy);
  addListCard("🎭 BAN誘導・駆け引き", st.ban_bait_tactics);
  wrap.appendChild(grid);

  if ((st.pick_order_plan || []).length > 0) {
    const orderCard = el("div", "card");
    const sideTitle =
      res.ally_side === "blue" ? "🔵 Blue (先攻) 実戦Pick順プラン" : "🔴 Red (後攻) 実戦Pick順プラン";
    orderCard.appendChild(el("h4", "", sideTitle));
    const stepsList = el("div", "pick-order-list");
    for (const step of st.pick_order_plan) {
      const row = el("div", "pick-order-row");
      row.appendChild(el("span", "pick-phase-badge", step.phase));
      row.appendChild(el("span", "draft-slot-role", step.role));
      row.appendChild(el("strong", "pick-order-champ", step.champion));
      row.appendChild(el("span", "pick-order-reason", step.reason));
      stepsList.appendChild(row);
    }
    orderCard.appendChild(stepsList);
    wrap.appendChild(orderCard);
  }

  if ((st.pool_expansion || []).length > 0) {
    const expCard = el("div", "card accent-cyan");
    expCard.appendChild(el("h4", "", "✨ 使えると戦略の幅が広がるおすすめチャンピオン"));
    const expGrid = el("div", "expansion-grid");
    for (const item of st.pool_expansion) {
      const box = el("div", "expansion-item");
      const top = el("div", "expansion-item-head");
      top.appendChild(el("span", "draft-slot-role", item.role));
      top.appendChild(el("strong", "", item.champion));
      box.appendChild(top);
      box.appendChild(el("p", "body-text", item.reason));
      expGrid.appendChild(box);
    }
    expCard.appendChild(expGrid);
    wrap.appendChild(expCard);
  }

  dom.aiStrategyArea.appendChild(wrap);
}

async function requestAiStrategy() {
  if (state.dirty.ally || state.dirty.enemy) {
    const unsaved = [
      state.dirty.ally ? `自チーム(チーム${state.allySlot})` : null,
      state.dirty.enemy ? `敵チーム(チーム${state.enemySlot})` : null,
    ].filter(Boolean);
    const shouldSave = window.confirm(
      `${unsaved.join("・")} に未保存の変更があります。\n現在の編成を保存してからAI戦略を提案しますか？\n（「キャンセル」を押すと保存済みデータで分析します）`
    );
    if (shouldSave) {
      if (state.dirty.ally) await saveTeamSlot("ally");
      if (state.dirty.enemy) await saveTeamSlot("enemy");
    }
  }

  dom.btnGenerateStrategy.disabled = true;
  showStrategyLoading();
  try {
    const res = await apiJson("/api/draft/strategy", {
      method: "POST",
      body: JSON.stringify({
        force_refresh: dom.strategyForceRefresh.checked,
        use_web_search: dom.strategyWebSearch.checked,
      }),
    });
    renderStrategyResult(res);
  } catch (err) {
    renderStrategyResult({
      mode: "error",
      error_code: err.code || "network",
      error_retryable: typeof err.retryable === "boolean" ? err.retryable : true,
      summary_text: err.message,
    });
  } finally {
    dom.btnGenerateStrategy.disabled = false;
  }
}

/* --- Events & Init --- */

function bindEvents() {
  dom.sideSwitch.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => saveDraftPatch({ ally_side: btn.dataset.side }));
  });

  dom.btnSwapSides.addEventListener("click", async () => {
    const tmpSlot = state.allySlot;
    state.allySlot = state.enemySlot;
    state.enemySlot = tmpSlot;
    const tmpPools = state.workingPools.ally;
    state.workingPools.ally = state.workingPools.enemy;
    state.workingPools.enemy = tmpPools;
    const tmpDirty = state.dirty.ally;
    state.dirty.ally = state.dirty.enemy;
    state.dirty.enemy = tmpDirty;

    const updated = await apiJson("/api/draft/swap-sides", { method: "POST" });
    state.swapSource = null;
    notifyDraftUpdated(updated);
    renderAll();
  });

  dom.myRoleTabs.querySelectorAll(".role-tab").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await saveDraftPatch({ my_role: btn.dataset.role });
      selectTarget({ kind: "pick", side: "ally", role: btn.dataset.role });
    });
  });

  dom.btnSaveAllySlot.addEventListener("click", () => saveTeamSlot("ally"));
  dom.btnSaveEnemySlot.addEventListener("click", () => saveTeamSlot("enemy"));

  dom.searchInput.addEventListener("input", () => {
    state.paletteQuery = dom.searchInput.value;
    renderChampPalette();
  });
  dom.searchInput.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      const filtered = getFilteredPaletteChampions();
      if (filtered.length > 0) {
        assignChampionToTarget(filtered[0].id, state.selectedTarget);
        dom.searchInput.value = "";
        state.paletteQuery = "";
        renderChampPalette();
      }
    }
  });

  dom.paletteRoleFilters.querySelectorAll(".palette-filter-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.paletteFilter = btn.dataset.filter;
      renderChampPalette();
    });
  });

  // 画面下パレット領域を「枠外ドロップ削除」の受け皿にもする
  dom.palettePane.addEventListener("dragover", (ev) => {
    if (state.drag && state.drag.sourceKind !== "gallery") {
      ev.preventDefault();
      dom.palettePane.classList.add("trash-hover");
    }
  });
  dom.palettePane.addEventListener("dragleave", (ev) => {
    if (!dom.palettePane.contains(ev.relatedTarget)) {
      dom.palettePane.classList.remove("trash-hover");
    }
  });
  dom.palettePane.addEventListener("drop", async (ev) => {
    dom.palettePane.classList.remove("trash-hover");
    if (state.drag && state.drag.sourceKind !== "gallery") {
      ev.preventDefault();
      await finishDragEnd();
    }
  });

  dom.btnClearSlot.addEventListener("click", clearSelectedTarget);

  dom.btnReset.addEventListener("click", async () => {
    state.workingPools.ally = emptyPools();
    state.workingPools.enemy = emptyPools();
    state.dirty.ally = true;
    state.dirty.enemy = true;
    state.swapSource = null;
    const updated = await apiJson("/api/draft/reset", { method: "POST" });
    notifyDraftUpdated(updated);
    renderAll();
  });

  dom.btnGenerateStrategy.addEventListener("click", requestAiStrategy);

  if (syncChannel) {
    syncChannel.onmessage = (ev) => {
      if (ev.data?.type === "ui_updated") {
        applyThemeFromStorage();
      }
    };
  }
}

async function init() {
  applyThemeFromStorage();
  bindEvents();

  const [champData, profile, draft, slotsRes] = await Promise.all([
    apiJson("/api/champions"),
    apiJson("/api/profile"),
    apiJson("/api/draft"),
    apiJson("/api/teams/slots"),
  ]);

  state.latestPatch = champData.latest_patch;
  state.champions = champData.champions || [];
  state.championMap = new Map(state.champions.map((c) => [c.id, c]));
  state.profile = profile;
  state.draft = draft;
  state.slots = slotsRes.slots || [];

  state.allySlot = parseSlotNum(draft.ally_team_id, 1);
  state.enemySlot = parseSlotNum(draft.enemy_team_id, 2);

  // 登録済みスロットから初期ワーキングプールを読み込み（空ならドラフト上の現在Pickで補完）
  const initSide = (side, slotNum) => {
    const slot = getSlotData(slotNum);
    const pools = clonePools(slot?.role_pools);
    for (const r of ROLES) {
      const draftPick = draft[side]?.[r];
      if (draftPick && !pools[r].includes(draftPick)) {
        pools[r].unshift(draftPick);
        pools[r] = pools[r].slice(0, MAX_ROLE_POOL);
      }
    }
    state.workingPools[side] = pools;
  };
  initSide("ally", state.allySlot);
  initSide("enemy", state.enemySlot);

  const initRole = draft.my_role || "MID";
  state.selectedTarget = { kind: "pick", side: "ally", role: initRole };
  state.selectedLane = initRole;

  renderAll();
}

init().catch((err) => {
  dom.syncStatus.textContent = `初期化エラー: ${err.message}`;
});
