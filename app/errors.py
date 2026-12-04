"""アプリケーション全体のエラー分類・自動リトライ・統一例外を集約するモジュール。

各サービスに分散した try/except や HTTP ステータス判定をこのモジュールへ一元化し、
サービス境界（execute_with_retry / FastAPI グローバル例外ハンドラ）から包み込む形で利用する。
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")

_HTTP_CODE_RE = re.compile(r"\b(400|401|403|404|408|413|429|500|502|503|504)\b")

# リトライによって回復が見込める一時的HTTPステータス
RETRYABLE_HTTP_CODES: frozenset[int] = frozenset({408, 429, 500, 502, 503, 504})


class AppError(RuntimeError):
    """アプリ全体で統一して扱うエラー例外（HTTPハンドラ・UI表示と直結）。"""

    def __init__(
        self,
        message: str,
        *,
        code: str = "unknown",
        retryable: bool = False,
        http_status: int = 500,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.retryable = retryable
        self.http_status = http_status

    def to_dict(self) -> dict:
        return {
            "detail": self.message,
            "error_code": self.code,
            "error_retryable": self.retryable,
        }


# 後方互換エイリアス
AIUnavailableError = AppError


def extract_http_code(exc: Exception) -> int | None:
    """例外オブジェクトまたはメッセージからHTTPステータスコードを抽出する。"""
    raw_code = getattr(exc, "code", None)
    if isinstance(raw_code, int) and 100 <= raw_code <= 599:
        return raw_code
    m = _HTTP_CODE_RE.search(str(exc))
    return int(m.group(1)) if m else None


def is_transient_error(exc: Exception) -> bool:
    """自動リトライによって回復し得る一時障害（408/429/500/502/503/504・通信断）か判定する。"""
    if isinstance(exc, AppError):
        return exc.retryable
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True

    code = extract_http_code(exc)
    if code is not None:
        return code in RETRYABLE_HTTP_CODES

    status = str(getattr(exc, "status", "") or "").upper()
    if status in {"UNAVAILABLE", "DEADLINE_EXCEEDED", "INTERNAL", "RESOURCE_EXHAUSTED"}:
        return True

    low = str(exc).lower()
    return any(
        kw in low
        for kw in (
            "unavailable",
            "high demand",
            "overloaded",
            "temporarily",
            "deadline_exceeded",
            "timed out",
            "timeout",
            "connection reset",
            "connection aborted",
            "bad gateway",
        )
    )


def classify_error(exc: Exception) -> AppError:
    """任意の例外を原因別の AppError（コード・リトライ可否・日本語案内）へ正規化する。"""
    if isinstance(exc, AppError):
        return exc

    code = extract_http_code(exc)
    status = str(getattr(exc, "status", "") or "").upper()
    msg = str(exc)
    low = msg.lower()

    # 1. 認証エラー（401 / API_KEY_INVALID は 400 で返る場合あり）→ リトライ不可
    if (
        code == 401
        or status == "UNAUTHENTICATED"
        or "api_key_invalid" in low
        or "api key not valid" in low
        or "invalid api key" in low
    ):
        return AppError(
            "認証エラー（401）: Gemini APIキーが無効または誤っています。「⚙️ 設定」から正しい APIキー を確認・再登録してください。",
            code="auth",
            retryable=False,
            http_status=401,
        )

    # 2. 認可・権限エラー（403）→ リトライ不可
    if code == 403 or status == "PERMISSION_DENIED" or "permission_denied" in low:
        return AppError(
            "認可・権限エラー（403）: この APIキー には利用権限がありません（キー制限・対象外地域・プロジェクト設定などを Google AI Studio で確認してください）。",
            code="permission",
            retryable=False,
            http_status=403,
        )

    # 3. モデル未検出・廃止（404）→ リトライ不可
    if code == 404 or status == "NOT_FOUND" or "not_found" in low:
        return AppError(
            f"モデル未検出エラー（404）: 指定されたモデルが利用できません（GEMINI_MODEL 設定を確認してください）。詳細: {msg[:140]}",
            code="not_found",
            retryable=False,
            http_status=404,
        )

    # 4. 入力過大（413 / コンテキスト超過）→ リトライ不可
    if (
        code == 413
        or "token count exceeds" in low
        or "context length" in low
        or "payload too large" in low
    ):
        return AppError(
            "入力サイズ超過（413）: 送信内容が長すぎます。質問を短くしてお試しください。",
            code="payload_too_large",
            retryable=False,
            http_status=413,
        )

    # 5. 安全性フィルタ → リトライ不可
    if "safety" in low or "prohibited_content" in low or "blocked" in low:
        return AppError(
            "安全性ポリシーにより応答がブロックされました。表現を変えて質問してみてください。",
            code="safety",
            retryable=False,
            http_status=400,
        )

    # 6. リクエスト不正（400）→ リトライ不可
    if code == 400 or status == "INVALID_ARGUMENT":
        return AppError(
            f"リクエスト不正（400）: 入力内容またはリクエスト形式に問題があるため処理できませんでした（詳細: {msg[:140]}）。",
            code="bad_request",
            retryable=False,
            http_status=400,
        )

    # 7. レート制限 / クォータ超過（429）→ 短時間制限なら待機後リトライ可
    if code == 429 or status == "RESOURCE_EXHAUSTED" or "resource_exhausted" in low or "quota" in low:
        return AppError(
            "利用制限エラー（429）: Gemini API の回数制限または無料枠上限に達しました。少し待ってから再試行するか、別の APIキー へ切り替えてください。",
            code="rate_limit",
            retryable=True,
            http_status=429,
        )

    # 8. 一時的な高負荷・混雑（503）→ リトライ可
    if code == 503 or status == "UNAVAILABLE" or "unavailable" in low or "high demand" in low or "overloaded" in low:
        return AppError(
            "一時混雑エラー（503）: Gemini サーバーが混雑しています（自動リトライ後も応答なし）。数秒〜数十秒おいてから「もう一度試す」を押してください。",
            code="overloaded",
            retryable=True,
            http_status=503,
        )

    # 9. タイムアウト（408 / 504 / TimeoutError）→ リトライ可
    if (
        code in (408, 504)
        or status == "DEADLINE_EXCEEDED"
        or isinstance(exc, TimeoutError)
        or "timeout" in low
        or "timed out" in low
        or "deadline_exceeded" in low
    ):
        return AppError(
            f"タイムアウトエラー（{code or 'Timeout'}）: Gemini サーバーからの応答が時間内に返りませんでした。もう一度お試しください。",
            code="timeout",
            retryable=True,
            http_status=504,
        )

    # 10. サーバー内部エラー / ゲートウェイエラー（500 / 502）→ リトライ可
    if code in (500, 502) or status == "INTERNAL":
        return AppError(
            f"サーバー一時エラー（{code or 500}）: Gemini サーバー側で一時的な障害が発生しました。少し待ってからもう一度お試しください。",
            code="server_error",
            retryable=True,
            http_status=code or 500,
        )

    # 11. ネットワーク接続エラー → リトライ可
    if isinstance(exc, ConnectionError) or "connection" in low or "dns" in low or "network" in low:
        return AppError(
            "ネットワークエラー: Gemini サーバーへ接続できませんでした。インターネット接続を確認してからもう一度お試しください。",
            code="network",
            retryable=True,
            http_status=503,
        )

    return AppError(
        f"予期しないエラーが発生しました（{type(exc).__name__}: {msg[:160]}）。",
        code="unknown",
        retryable=True,
        http_status=500,
    )


def execute_with_retry(
    fn: Callable[[], T],
    *,
    max_retries: int = 2,
    base_delay_sec: float = 1.5,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> T:
    """外部サービス呼び出しを包み込み、一時障害のみ自動リトライし最終失敗時は AppError へ統一する。"""
    for attempt in range(max_retries + 1):
        try:
            return fn()
        except Exception as exc:
            if attempt < max_retries and is_transient_error(exc):
                sleep_fn(base_delay_sec * (attempt + 1))
                continue
            raise classify_error(exc) from exc
    raise AppError("リトライ処理が異常終了しました。", code="unknown", retryable=True)
