"""分離起動モード（*_SERVICE_URL 設定時）に別ポートのサービスへ転送する軽量HTTPプロキシ。"""

from __future__ import annotations

import urllib.error
import urllib.request
from collections.abc import Callable

from fastapi import APIRouter, Request, Response

from app.errors import AppError

HttpForwarder = Callable[[str, str, bytes, dict[str, str]], tuple[int, bytes, str]]


def _default_forward(
    method: str,
    target_url: str,
    body: bytes,
    headers: dict[str, str],
) -> tuple[int, bytes, str]:
    req = urllib.request.Request(
        target_url,
        data=body if method in ("POST", "PUT", "PATCH") else None,
        headers=headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            content_type = resp.headers.get("Content-Type", "application/json")
            return resp.status, resp.read(), content_type
    except urllib.error.HTTPError as http_err:
        content_type = http_err.headers.get("Content-Type", "application/json")
        return http_err.code, http_err.read(), content_type
    except Exception as exc:
        raise AppError(
            f"分離サービス ({target_url}) へ接続できませんでした: {exc}",
            code="network",
            retryable=True,
            http_status=503,
        ) from exc


def create_proxy_router(
    routes: list[tuple[str, list[str]]],
    target_base_url: str,
    *,
    forwarder: HttpForwarder | None = None,
) -> APIRouter:
    """指定パス群を外部サービスURLへそのままプロキシ転送する APIRouter を生成する。"""
    router = APIRouter()
    base = target_base_url.rstrip("/")
    forward = forwarder or _default_forward

    for path, methods in routes:

        async def _proxy_endpoint(request: Request) -> Response:
            query = f"?{request.url.query}" if request.url.query else ""
            target_url = f"{base}{request.url.path}{query}"
            body = await request.body()
            fwd_headers = {}
            if "content-type" in request.headers:
                fwd_headers["Content-Type"] = request.headers["content-type"]
            status, payload, content_type = forward(
                request.method, target_url, body, fwd_headers
            )
            return Response(content=payload, status_code=status, media_type=content_type)

        router.add_api_route(path, _proxy_endpoint, methods=methods)

    return router
