/**
 * ローカルFastAPIサーバーとの共通通信ユーティリティ（統一エラー解析ラッパー）。
 */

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
