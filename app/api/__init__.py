"""ドメイン別 FastAPI ルーター＆単独起動アプリパッケージ。"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.errors import AppError, classify_error


def install_error_handlers(fastapi_app: FastAPI) -> None:
    """単体起動サービス・統合ゲートウェイ共通のグローバル例外ハンドラを登録する。"""

    @fastapi_app.exception_handler(AppError)
    async def _handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.to_dict())

    @fastapi_app.exception_handler(Exception)
    async def _handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        err = classify_error(exc)
        return JSONResponse(status_code=err.http_status, content=err.to_dict())
