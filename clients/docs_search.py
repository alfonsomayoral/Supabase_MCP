# clients/docs_search.py
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional

import httpx

from .http_client import AsyncHttpClient, HttpClientConfig


@dataclass
class DocsSearchClient:
    """
    Docs search client used by the MCP `search_docs` tool.

    Strategy:
      1) If docs_search_api_url is provided, call it as:
           GET {docs_search_api_url}?q=<query>&limit=<limit>
         Expected response: { "results": [ {title,url,snippet}, ... ] } OR a list.
      2) Else fallback to GitHub code search against the Supabase monorepo,
         which is a decent approximation when self-hosting without Supabase's
         internal doc index.

    This keeps the client portable and avoids hard-depending on Supabase’s internal search infra.
    """

    docs_search_api_url: str | None = None
    github_token: str | None = None
    github_repo: str = "supabase/supabase"
    user_agent: str = "supabase-mcp-python/0.1"
    timeout_s: float = 20.0

    def __post_init__(self) -> None:
        self._http_docs: AsyncHttpClient | None = None
        if self.docs_search_api_url:
            self._http_docs = AsyncHttpClient(
                HttpClientConfig(
                    base_url=self.docs_search_api_url.rstrip("/"),
                    access_token=None,
                    user_agent=self.user_agent,
                    timeout_s=self.timeout_s,
                )
            )
        self._gh = httpx.AsyncClient(
            base_url="https://api.github.com",
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": self.user_agent,
                **(
                    {"Authorization": f"Bearer {self.github_token}"}
                    if self.github_token
                    else {}
                ),
            },
            timeout=httpx.Timeout(self.timeout_s),
            follow_redirects=True,
        )

    async def aclose(self) -> None:
        if self._http_docs is not None:
            await self._http_docs.aclose()
        await self._gh.aclose()

    async def search_docs(self, query: str, *, limit: int = 5) -> List[Dict[str, Any]]:
        q = (query or "").strip()
        if not q:
            return []

        # 1) Optional dedicated docs search endpoint
        if self._http_docs is not None:
            try:
                data = await self._http_docs.request_json(
                    "GET",
                    "/",
                    params={"q": q, "limit": int(limit)},
                )
                if isinstance(data, dict) and isinstance(data.get("results"), list):
                    return list(data["results"])
                if isinstance(data, list):
                    return list(data)
            except Exception:
                # Fall back to GitHub
                pass

        # 2) GitHub code search fallback
        # Try to bias toward docs content paths without being too strict.
        # This may not return snippets unless you fetch each file; we keep it lightweight.
        gh_query = f'{q} repo:{self.github_repo} path:apps/docs'
        params = {"q": gh_query, "per_page": min(max(int(limit), 1), 10)}
        resp = await self._gh.get("/search/code", params=params)
        resp.raise_for_status()
        payload = resp.json()

        items = payload.get("items", []) if isinstance(payload, dict) else []
        results: List[Dict[str, Any]] = []
        for it in items[:limit]:
            if not isinstance(it, dict):
                continue
            results.append(
                {
                    "title": it.get("path") or it.get("name") or "result",
                    "url": it.get("html_url"),
                    "snippet": None,  # GitHub Search API doesn't include content snippets by default
                    "source": "github",
                }
            )
        return results
