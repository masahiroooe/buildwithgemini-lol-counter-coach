/**
 * 構造化レスポンスから Hextech カード・スキルCD表・1v1比較・AIアドバイスを描画するモジュール。
 * （旧A2UIの代替：LLMにUI JSONを書かせずフロントコード側で安全・高速に描画する）
 */

export function el(tag, className = "", text = null) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== null && text !== undefined) node.textContent = String(text);
  return node;
}

/**
 * チャンピオンのヒーローヘッダーと鮮度バッジ・バランス変更バナーを描画する。
 */
export function renderChampionHero(overview, dom) {
  const { champion, freshness } = overview;
  dom.hero.style.backgroundImage = `url('${champion.splash_url}')`;
  dom.heroIcon.src = champion.icon_url;
  dom.heroIcon.alt = champion.name_ja;
  dom.heroName.textContent = `${champion.name_ja} (${champion.ddragon_id})`;
  dom.heroSubtitle.textContent = champion.title_ja
    ? `${champion.title_ja} — Patch ${champion.patch_version} / リソース: ${champion.resource}`
    : `Patch ${champion.patch_version} / リソース: ${champion.resource}`;

  dom.freshnessBadge.className = `freshness-badge ${freshness.status}`;
  dom.freshnessBadge.textContent = freshness.label;
  dom.freshnessBadge.classList.remove("hidden");

  dom.statsInline.innerHTML = "";
  const s = champion.stats;
  const statPairs = [
    `HP ${s.hp} (+${s.hp_per_level})`,
    `AR ${s.armor}`,
    `MR ${s.mr}`,
    `AD ${s.ad}`,
    `射程 ${s.attack_range}`,
    `MS ${s.move_speed}`,
  ];
  for (const label of statPairs) {
    dom.statsInline.appendChild(el("span", "stat-tag", label));
  }

  dom.btnRefresh.textContent = overview.matchup
    ? "🔄 最新パッチで再分析 (AI)"
    : "✨ AIで対策を作成";
  dom.btnRefresh.classList.remove("hidden");
  dom.btnEdit.classList.remove("hidden");

  if (freshness.has_balance_change && freshness.balance_changes.length > 0) {
    dom.diffBanner.innerHTML = "";
    dom.diffBanner.appendChild(
      el("strong", "", `⚡ パッチ変更を自動検知（${freshness.record_patch || "旧"} → ${freshness.latest_patch}）: `)
    );
    const items = freshness.balance_changes.map(
      (c) => `${c.field} ${c.before} → ${c.after}`
    );
    dom.diffBanner.appendChild(document.createTextNode(items.join(" / ")));
    dom.diffBanner.classList.remove("hidden");
  } else {
    dom.diffBanner.classList.add("hidden");
  }
}

/**
 * 左ペインのカード群（対策カード・持ちチャンプ適合度・1v1比較・スキルCD表）を描画する。
 */
export function renderAnalysisCards(overview, container, handlers) {
  container.innerHTML = "";
  const { champion, matchup, pool_matches: poolMatches, head_to_head: h2h, active_role: activeRole } = overview;

  // 1. 対策データカード
  const matchupCard = el("div", "card");
  const titleRow = el("h4");
  titleRow.appendChild(el("span", "", `⚔️ 対 ${champion.name_ja} カウンターガイド`));
  const SOURCE_LABELS = {
    seed: "初期データ",
    ai: "AI作成",
    user: "手動編集",
  };
  if (matchup) {
    const srcLabel = SOURCE_LABELS[matchup.source] || matchup.source;
    titleRow.appendChild(el("span", "stat-tag", `${matchup.lane} / ${srcLabel}`));
  }
  matchupCard.appendChild(titleRow);

  if (matchup) {
    const cols = el("div", "matchup-columns");

    const goodBox = el("div", "matchup-box good");
    goodBox.appendChild(el("div", "matchup-box-title", "✅ 推奨カウンター（有利ピック）"));
    const goodTags = el("div", "tag-list");
    for (const name of matchup.recommended_counters) {
      goodTags.appendChild(el("span", "champ-tag", name));
    }
    goodBox.appendChild(goodTags);
    goodBox.appendChild(el("p", "body-text", matchup.counter_reasons || "（理由未記入）"));

    const badBox = el("div", "matchup-box bad");
    badBox.appendChild(el("div", "matchup-box-title", "❌ 出してはいけないNGピック（不利対面）"));
    const badTags = el("div", "tag-list");
    for (const name of matchup.do_not_pick) {
      badTags.appendChild(el("span", "champ-tag", name));
    }
    badBox.appendChild(badTags);
    badBox.appendChild(el("p", "body-text", matchup.do_not_pick_reasons || "（理由未記入）"));

    cols.appendChild(goodBox);
    cols.appendChild(badBox);
    matchupCard.appendChild(cols);

    const tips = el("div", "tips-box");
    tips.appendChild(el("strong", "", "💡 立ち回り・ウェーブ管理・CD対策: "));
    tips.appendChild(document.createTextNode(matchup.playstyle_tips || "（未記入）"));
    matchupCard.appendChild(tips);
  } else {
    const emptyMsg = el(
      "p",
      "body-text",
      `${champion.name_ja} の対策データはまだ未作成です。右上の「✨ AIで対策を作成」（作成後は0トークンで保存・再利用）か、「✏️ 手動編集 (0トークン)」から直接登録できます。`
    );
    matchupCard.appendChild(emptyMsg);
  }
  container.appendChild(matchupCard);

  // 2. 自分のロール別持ちチャンプとの相性カード（0トークン）
  if (poolMatches && poolMatches.length > 0) {
    const poolCard = el("div", "card accent-cyan");
    poolCard.appendChild(
      el("h4", "", `🛡️ ${activeRole} 持ちチャンプとの相性（0トークン判定）`)
    );
    const grid = el("div", "pool-match-grid");
    for (const item of poolMatches) {
      const box = el("div", `pool-match-item ${item.verdict}`);
      const img = el("img");
      img.src = item.icon_url;
      img.alt = item.name_ja;
      box.appendChild(img);

      const textWrap = el("div", "pool-match-text");
      const badge =
        item.verdict === "good" ? "✅ " : item.verdict === "bad" ? "❌ " : "➖ ";
      textWrap.appendChild(el("div", "pool-match-name", `${badge}${item.name_ja}`));
      textWrap.appendChild(el("div", "pool-match-reason", item.reason));
      box.appendChild(textWrap);

      box.addEventListener("click", () => handlers.onSelectMyChampion(item.champion_id));
      grid.appendChild(box);
    }
    poolCard.appendChild(grid);
    container.appendChild(poolCard);
  }

  // 3. 1v1 基礎ステータス & CD比較カード（自分の持ちチャンプ選択時・0トークン）
  if (h2h) {
    const h2hCard = el("div", "card accent-cyan");
    const header = el("h4");
    header.appendChild(
      el("span", "", `⚖️ 1v1 数値比較: ${h2h.my_champion.name_ja} vs ${h2h.opponent.name_ja}`)
    );
    const askBtn = el("button", "btn-outline", "🧠 この1v1の勝ち方をAIに聞く");
    askBtn.type = "button";
    askBtn.addEventListener("click", () => handlers.onAskHeadToHead());
    header.appendChild(askBtn);
    h2hCard.appendChild(header);

    const table = el("table", "data-table");
    const thead = el("thead");
    const htr = el("tr");
    htr.appendChild(el("th", "", "項目"));
    htr.appendChild(el("th", "", `自軍: ${h2h.my_champion.name_ja}`));
    htr.appendChild(el("th", "", `対面: ${h2h.opponent.name_ja}`));
    thead.appendChild(htr);
    table.appendChild(thead);

    const tbody = el("tbody");
    for (const row of h2h.stat_rows) {
      const tr = el("tr");
      tr.appendChild(el("td", "", row.label));
      tr.appendChild(el("td", row.advantage === "me" ? "adv-me" : "", row.my_value));
      tr.appendChild(
        el("td", row.advantage === "opponent" ? "adv-opponent" : "", row.opponent_value)
      );
      tbody.appendChild(tr);
    }
    table.appendChild(tbody);
    h2hCard.appendChild(table);

    if (h2h.cooldown_notes && h2h.cooldown_notes.length > 0) {
      const ul = el("ul", "notes-list");
      for (const note of h2h.cooldown_notes) {
        ul.appendChild(el("li", "", note));
      }
      h2hCard.appendChild(ul);
    }
    container.appendChild(h2hCard);
  }

  // 4. Q/W/E/R スキルCD・射程テーブル（Data Dragon実数値・0トークン）
  if (champion.skills && champion.skills.length > 0) {
    const skillCard = el("div", "card");
    skillCard.appendChild(
      el("h4", "", `📘 ${champion.name_ja} スキルCD・射程（Patch ${champion.patch_version}）`)
    );
    const table = el("table", "data-table");
    const thead = el("thead");
    const htr = el("tr");
    for (const h of ["キー", "スキル名・効果", "CD", "コスト", "射程"]) {
      htr.appendChild(el("th", "", h));
    }
    thead.appendChild(htr);
    table.appendChild(thead);

    const tbody = el("tbody");
    for (const sk of champion.skills) {
      const tr = el("tr");
      const keyTd = el("td");
      keyTd.appendChild(el("span", "skill-key", sk.key));
      tr.appendChild(keyTd);

      const nameTd = el("td");
      nameTd.appendChild(el("div", "", sk.name));
      if (sk.description) {
        nameTd.appendChild(el("div", "skill-desc", sk.description));
      }
      tr.appendChild(nameTd);

      tr.appendChild(el("td", "", sk.cooldown));
      tr.appendChild(el("td", "", sk.cost));
      tr.appendChild(el("td", "", sk.range));
      tbody.appendChild(tr);
    }
    table.appendChild(tbody);
    skillCard.appendChild(table);
    container.appendChild(skillCard);
  }
}

/**
 * 右ペインのチャットログにユーザー発言または構造化コーチ回答を追加する。
 */
export function appendUserMessage(logEl, text) {
  const wrap = el("div", "chat-msg user");
  wrap.appendChild(el("div", "chat-meta", "YOU"));
  wrap.appendChild(el("div", "chat-bubble", text));
  logEl.appendChild(wrap);
  logEl.scrollTop = logEl.scrollHeight;
}

export function appendLoadingMessage(logEl, label = "分析中") {
  const wrap = el("div", "chat-msg agent");
  const meta = el("div", "chat-meta");
  meta.appendChild(el("span", "", "COACH"));
  meta.appendChild(el("span", "mode-badge ai", "通信中"));
  wrap.appendChild(meta);

  const bubble = el("div", "chat-bubble loading-bubble");
  const row = el("div", "loading-row");
  row.appendChild(el("span", "hex-spinner"));

  const title = el("span", "loading-title");
  title.appendChild(document.createTextNode(label));
  const dots = el("span", "loading-dots");
  dots.appendChild(el("span"));
  dots.appendChild(el("span"));
  dots.appendChild(el("span"));
  title.appendChild(dots);
  row.appendChild(title);

  const elapsedEl = el("span", "loading-elapsed", "0秒");
  row.appendChild(elapsedEl);
  bubble.appendChild(row);

  bubble.appendChild(el("div", "loading-bar"));
  const hintEl = el("div", "loading-hint", "応答を待っています…");
  bubble.appendChild(hintEl);

  wrap.appendChild(bubble);
  logEl.appendChild(wrap);
  logEl.scrollTop = logEl.scrollHeight;

  const startedAt = Date.now();
  wrap._loadingTimer = window.setInterval(() => {
    const sec = Math.floor((Date.now() - startedAt) / 1000);
    elapsedEl.textContent = `${sec}秒`;
    if (sec >= 15) {
      hintEl.textContent =
        "Gemini サーバーが混雑している可能性があります（自動リトライ中…）";
    } else if (sec >= 6) {
      hintEl.textContent =
        "AI が回答を生成しています（混雑時は 15〜30 秒ほどかかることがあります）";
    }
  }, 500);

  return wrap;
}

const ERROR_BADGE_LABELS = {
  no_key: "APIキー未設定",
  auth: "認証エラー",
  permission: "認可・権限エラー",
  not_found: "モデル未検出",
  bad_request: "リクエスト不正",
  payload_too_large: "入力過大",
  safety: "安全性ブロック",
  rate_limit: "利用制限",
  overloaded: "一時混雑",
  timeout: "タイムアウト",
  server_error: "サーバー障害",
  network: "通信エラー",
};

const SETTINGS_ACTION_ERROR_CODES = new Set(["no_key", "auth", "permission", "rate_limit"]);

export function renderCoachMessage(wrap, res, { onRetry = null, onOpenSettings = null } = {}) {
  if (wrap._loadingTimer) {
    window.clearInterval(wrap._loadingTimer);
    wrap._loadingTimer = null;
  }
  wrap.innerHTML = "";
  const meta = el("div", "chat-meta");
  meta.appendChild(el("span", "", "COACH"));

  if (res.mode === "error") {
    const errLabel = ERROR_BADGE_LABELS[res.error_code] || "エラー";
    meta.appendChild(el("span", "mode-badge err", errLabel));
  } else if (res.used_ai) {
    const tokLabel = `🤖 AI分析（${res.tokens_used} トークン）`;
    meta.appendChild(el("span", "mode-badge ai", tokLabel));
    if (res.used_web_search) {
      meta.appendChild(el("span", "mode-badge ai", "🌐 最新メタ検索"));
    }
  } else if (res.cache_hit) {
    meta.appendChild(el("span", "mode-badge zero", "⚡ 0トークン（保存履歴）"));
  } else {
    meta.appendChild(el("span", "mode-badge zero", "⚡ 0トークン（保存データ）"));
  }
  wrap.appendChild(meta);

  const bubble = el("div", "chat-bubble");

  if (res.advice) {
    bubble.appendChild(el("strong", "", `🎯 ${res.advice.headline}`));

    const addSection = (title, items) => {
      if (!items || items.length === 0) return;
      const sec = el("div", "advice-section");
      sec.appendChild(el("div", "advice-section-title", title));
      const ul = el("ul", "advice-list");
      for (const item of items) {
        ul.appendChild(el("li", "", item));
      }
      sec.appendChild(ul);
      bubble.appendChild(sec);
    };

    if (res.advice.recommended_picks?.length) {
      addSection("✅ 推奨ピック", [res.advice.recommended_picks.join(" / ")]);
    }
    if (res.advice.avoid_picks?.length) {
      addSection("❌ 避けるピック", [res.advice.avoid_picks.join(" / ")]);
    }
    addSection("🌊 レーン戦・ウェーブ管理", res.advice.lane_plan);
    addSection("⏱️ スキルCDの隙・トレード", res.advice.cooldown_punish);
    addSection("⚡ パワースパイク", res.advice.power_spikes);
    addSection("🗺️ マクロ・集団戦", res.advice.macro_tips);
  } else {
    bubble.textContent = res.summary_text || "データを更新しました。左ペインをご確認ください。";
  }

  if (res.mode === "error") {
    const retryRow = el("div", "retry-row");
    const canRetry = res.error_retryable !== false && typeof onRetry === "function";
    if (canRetry) {
      const retryBtn = el("button", "btn-outline", "🔄 もう一度試す");
      retryBtn.type = "button";
      retryBtn.addEventListener("click", () => onRetry());
      retryRow.appendChild(retryBtn);
    }
    if (SETTINGS_ACTION_ERROR_CODES.has(res.error_code) && typeof onOpenSettings === "function") {
      const setBtn = el("button", "btn-ghost", "⚙️ APIキー設定を開く");
      setBtn.type = "button";
      setBtn.addEventListener("click", () => onOpenSettings());
      retryRow.appendChild(setBtn);
    }
    if (retryRow.childNodes.length > 0) {
      bubble.appendChild(retryRow);
    }
  }

  wrap.appendChild(bubble);
}
