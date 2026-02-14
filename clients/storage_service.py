# clients/storage_service.py
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional

import httpx

from .http_client import AsyncHttpClient, HttpClientConfig


@dataclass
class StorageServiceClient:
    """
    Client for a project's Storage API.

    Typical endpoints (project side):
      - GET  {project_url}/storage/v1/bucket    (list buckets)

    Auth:
      Provide a key with sufficient privileges (usually a secret/service role key)
      via:
        - apikey header
        - Authorization: Bearer <key>
    """

    project_url: str
    api_key: str
    timeout_s: float = 20.0
    user_agent: str = "supabase-mcp-python/0.1"

    def __post_init__(self) -> None:
        base = self.project_url.rstrip("/")
        headers = {
            "apikey": self.api_key,
            "Authorization": f"Bearer {self.api_key}",
        }
        cfg = HttpClientConfig(
            base_url=base,
            access_token=None,  # we set Authorization ourselves (not Bearer PAT)
            user_agent=self.user_agent,
            timeout_s=self.timeout_s,
            default_headers=headers,
        )
        self._http = AsyncHttpClient(cfg)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def list_buckets(self) -> List[Dict[str, Any]]:
        data = await self._http.request_json("GET", "/storage/v1/bucket")
        return data if isinstance(data, list) else [data]  # type: ignore[return-value]

    async def get_bucket(self, bucket_id: str) -> Dict[str, Any]:
        data = await self._http.request_json("GET", f"/storage/v1/bucket/{bucket_id}")
        if not isinstance(data, dict):
            raise TypeError("Unexpected response type for get_bucket")
        return data
