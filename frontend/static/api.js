/**
 * ローカルFastAPIサーバーとの共通通信・UI共有ユーティリティ。
 */

export const UI_STORAGE_KEY = "lol_coach_ui_settings_v1";
export const SYNC_CHANNEL_NAME = "lol_coach_sync";
export const ROLES = ["TOP", "JG", "MID", "BOT", "SUP"];

export function getChampionSummaryFromMap(championMap, cid, latestPatch = "16.19.1") {
  const key = String(cid || "").toLowerCase();
  return (
    championMap.get(key) || {
      id: key,
      ddragon_id: key.charAt(0).toUpperCase() + key.slice(1),
      name_ja: key,
      roles: [],
      icon_url: `https://ddragon.leagueoflegends.com/cdn/${latestPatch || "16.19.1"}/img/champion/${key.charAt(0).toUpperCase() + key.slice(1)}.png`,
    }
  );
}

export function applyStoredUiTheme() {
  try {
    const raw = JSON.parse(localStorage.getItem(UI_STORAGE_KEY) || "null");
    if (raw) {
      document.documentElement.dataset.theme = raw.theme || "hextech";
      document.documentElement.dataset.density = raw.density || "comfortable";
      document.documentElement.dataset.font = raw.font_size || "md";
    }
  } catch {
    // ストレージ無効環境は無視
  }
}

export class ApiError extends Error {
  constructor(message, { code = "unknown", retryable = true, status = 0 } = {}) {
    super(message);
    this.code = code;
    this.retryable = retryable;
    this.status = status;
  }
}

export async function apiJson(url, options = {}) {
  let res;
  try {
    res = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
  } catch {
    throw new ApiError(
      "ローカルサーバーへ接続できませんでした。サーバーが起動しているか確認してください。",
      { code: "network", retryable: true }
    );
  }

  const rawText = await res.text();
  let data = null;
  if (rawText) {
    try {
      data = JSON.parse(rawText);
    } catch {
      throw new ApiError(
        `サーバー応答エラー (HTTP ${res.status}): ${rawText.slice(0, 140)}`,
        { code: "server_error", retryable: res.status >= 500, status: res.status }
      );
    }
  }

  if (!res.ok) {
    throw new ApiError((data && data.detail) || `HTTP ${res.status}`, {
      code: (data && data.error_code) || "unknown",
      retryable:
        data && typeof data.error_retryable === "boolean"
          ? data.error_retryable
          : res.status >= 500,
      status: res.status,
    });
  }
  return data;
}
