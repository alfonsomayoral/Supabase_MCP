# clients/http_client.py
from __future__ import annotations

import asyncio
import json
import random
from dataclasses import dataclass
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple, Union

import httpx


Json = Union[Dict[str, Any], list, str, int, float, bool, None]


class HttpApiError(RuntimeError):
    """Raised for non-2xx HTTP responses."""

    def __init__(
        self,
        *,
        method: str,
        url: str,
        status_code: int,
        message: str | None = None,
        response_text: str | None = None,
        response_json: Json | None = None,
        request_id: str | None = None,
    ) -> None:
        self.method = method
        self.url = url
        self.status_code = status_code
        self.message = message or f"HTTP {status_code}"
        self.response_text = response_text
        self.response_json = response_json
        self.request_id = request_id
        super().__init__(self.__str__())

    def __str__(self) -> str:
        rid = f" request_id={self.request_id}" if self.request_id else ""
        return f"{self.method} {self.url} -> {self.status_code}{rid}: {self.message}"


@dataclass(frozen=True)
class HttpClientConfig:
    base_url: str
    access_token: str | None = None
    user_agent: str = "supabase-mcp-python/0.1"
    timeout_s: float = 30.0
    max_retries: int = 4
    retry_backoff_s: float = 0.35
    retry_statuses: Tuple[int, ...] = (429, 500, 502, 503, 504)
    follow_redirects: bool = True
    default_headers: Mapping[str, str] | None = None


def _merge_headers(*parts: Optional[Mapping[str, str]]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for p in parts:
        if not p:
            continue
        for k, v in p.items():
            out[str(k)] = str(v)
    return out


class AsyncHttpClient:
    """
    Small wrapper around httpx.AsyncClient with retries and JSON helpers.
    """

    def __init__(self, config: HttpClientConfig) -> None:
        self._config = config
        headers = {
            "User-Agent": config.user_agent,
            "Accept": "application/json",
        }
        if config.access_token:
            headers["Authorization"] = f"Bearer {config.access_token}"
        if config.default_headers:
            headers.update({k: v for k, v in config.default_headers.items()})

        self._client = httpx.AsyncClient(
            base_url=config.base_url.rstrip("/"),
            headers=headers,
            timeout=httpx.Timeout(config.timeout_s),
            follow_redirects=config.follow_redirects,
        )

    @property
    def base_url(self) -> str:
        return self._config.base_url.rstrip("/")

    async def aclose(self) -> None:
        await self._client.aclose()

    def _should_retry(self, exc: Exception | None, resp: httpx.Response | None) -> bool:
        if exc is not None:
            # Network errors, timeouts, TLS, etc.
            return True
        if resp is None:
            return False
        return resp.status_code in self._config.retry_statuses

    async def _sleep_backoff(self, attempt: int, retry_after: str | None) -> None:
        # If server gives Retry-After, honor it (seconds).
        if retry_after:
            try:
                sec = float(retry_after)
                await asyncio.sleep(min(sec, 30.0))
                return
            except ValueError:
                pass

        # Exponential backoff with jitter.
        base = self._config.retry_backoff_s * (2**attempt)
        jitter = random.random() * self._config.retry_backoff_s
        await asyncio.sleep(min(base + jitter, 30.0))

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        json_body: Any | None = None,
        data: Any | None = None,
        files: Any | None = None,
        expected_content_type: str | None = None,
    ) -> httpx.Response:
        """
        Low-level request with retries; returns the response (even if non-2xx).
        """
        method_u = method.upper().strip()
        path_n = path if path.startswith("/") else f"/{path}"
        merged_headers = _merge_headers(headers)

        last_exc: Exception | None = None
        last_resp: httpx.Response | None = None

        for attempt in range(self._config.max_retries + 1):
            try:
                resp = await self._client.request(
                    method_u,
                    path_n,
                    params=params,
                    headers=merged_headers,
                    json=json_body,
                    data=data,
                    files=files,
                )
                last_resp = resp

                if not self._should_retry(None, resp) or attempt == self._config.max_retries:
                    if expected_content_type is not None:
                        ct = resp.headers.get("content-type", "")
                        # Don't be too strict (some endpoints return application/json; charset=utf-8)
                        if expected_content_type not in ct:
                            # Still allow if status is error and it returns text
                            pass
                    return resp

                await self._sleep_backoff(attempt, resp.headers.get("retry-after"))
                continue

            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                if attempt == self._config.max_retries:
                    raise
                await self._sleep_backoff(attempt, None)

        # Shouldn't happen, but keep mypy happy
        if last_resp is not None:
            return last_resp
        if last_exc is not None:
            raise last_exc
        raise RuntimeError("request failed unexpectedly")

    async def request_json(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        json_body: Any | None = None,
        data: Any | None = None,
        files: Any | None = None,
    ) -> Json:
        resp = await self.request(
            method,
            path,
            params=params,
            headers=headers,
            json_body=json_body,
            data=data,
            files=files,
            expected_content_type="application/json",
        )
        if 200 <= resp.status_code < 300:
            if not resp.content:
                return None
            try:
                return resp.json()
            except json.JSONDecodeError:
                # Some endpoints might return text/json-ish content
                return resp.text
        raise self._to_http_error(method, resp)

    async def request_text(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        json_body: Any | None = None,
        data: Any | None = None,
        files: Any | None = None,
    ) -> str:
        resp = await self.request(
            method,
            path,
            params=params,
            headers=headers,
            json_body=json_body,
            data=data,
            files=files,
        )
        if 200 <= resp.status_code < 300:
            return resp.text
        raise self._to_http_error(method, resp)

    def _to_http_error(self, method: str, resp: httpx.Response) -> HttpApiError:
        request_id = resp.headers.get("x-request-id") or resp.headers.get("cf-ray")
        message = None
        resp_json: Json | None = None
        resp_text: str | None = None

        # Try to extract meaningful error
        try:
            resp_json = resp.json()
            if isinstance(resp_json, dict):
                # Common shapes: {message: "..."} or {error: {...}} etc.
                if "message" in resp_json and isinstance(resp_json["message"], str):
                    message = resp_json["message"]
                elif "error" in resp_json:
                    err = resp_json["error"]
                    if isinstance(err, dict):
                        message = err.get("message") or err.get("error") or None
                    elif isinstance(err, str):
                        message = err
        except Exception:
            resp_text = resp.text

        return HttpApiError(
            method=method.upper(),
            url=str(resp.request.url),
            status_code=resp.status_code,
            message=message,
            response_text=resp_text,
            response_json=resp_json,
            request_id=request_id,
        )
