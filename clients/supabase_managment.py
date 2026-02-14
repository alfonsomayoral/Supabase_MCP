# clients/supabase_management.py
from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .http_client import AsyncHttpClient, HttpClientConfig, Json


@dataclass
class SupabaseManagementClient:
    """
    Client for Supabase Management API (https://api.supabase.com).

    This client is designed to back MCP tools like:
      - list_projects, get_project, create_project, pause_project, restore_project
      - list_organizations, get_organization
      - get_logs, get_advisors
      - list_edge_functions, deploy_edge_function
      - branching tools: create/list/delete/merge/reset/rebase(push)
      - storage config tools

    Auth:
      Use a PAT or OAuth access token as Bearer.
    """

    access_token: str
    base_url: str = "https://api.supabase.com"
    timeout_s: float = 30.0
    user_agent: str = "supabase-mcp-python/0.1"

    def __post_init__(self) -> None:
        cfg = HttpClientConfig(
            base_url=self.base_url,
            access_token=self.access_token,
            user_agent=self.user_agent,
            timeout_s=self.timeout_s,
        )
        self._http = AsyncHttpClient(cfg)

    async def aclose(self) -> None:
        await self._http.aclose()

    # -------------------------
    # Projects
    # -------------------------

    async def list_projects(self) -> List[Dict[str, Any]]:
        data = await self._http.request_json("GET", "/v1/projects")
        return data if isinstance(data, list) else [data]  # type: ignore[return-value]

    async def get_project(self, project_ref: str) -> Dict[str, Any]:
        data = await self._http.request_json("GET", f"/v1/projects/{project_ref}")
        if not isinstance(data, dict):
            raise TypeError("Unexpected response type for get_project")
        return data

    async def create_project(
        self,
        *,
        name: str,
        organization_slug: str,
        db_pass: str,
        region: str | None = None,
        region_selection: Dict[str, Any] | None = None,
        desired_instance_size: str | None = None,
        kps_enabled: bool | None = None,
        template_url: str | None = None,
        extra: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "name": name,
            "organization_slug": organization_slug,
            "db_pass": db_pass,
        }
        if region is not None:
            body["region"] = region
        if region_selection is not None:
            body["region_selection"] = region_selection
        if desired_instance_size is not None:
            body["desired_instance_size"] = desired_instance_size
        if kps_enabled is not None:
            body["kps_enabled"] = kps_enabled
        if template_url is not None:
            body["template_url"] = template_url
        if extra:
            body.update(extra)

        data = await self._http.request_json("POST", "/v1/projects", json_body=body)
        if not isinstance(data, dict):
            raise TypeError("Unexpected response type for create_project")
        return data

    async def pause_project(self, project_ref: str) -> Dict[str, Any]:
        data = await self._http.request_json("POST", f"/v1/projects/{project_ref}/pause")
        if not isinstance(data, dict):
            raise TypeError("Unexpected response type for pause_project")
        return data

    async def restore_project(self, project_ref: str) -> Dict[str, Any]:
        data = await self._http.request_json("POST", f"/v1/projects/{project_ref}/restore")
        if not isinstance(data, dict):
            raise TypeError("Unexpected response type for restore_project")
        return data

    def derive_project_url(self, project_ref: str, project_payload: Dict[str, Any] | None = None) -> str:
        """
        Best-effort derivation of the project's public URL.
        If the Management API returns an API host/url, use it; otherwise fallback to https://{ref}.supabase.co.
        """
        if project_payload:
            for key in ("api_url", "project_url", "url"):
                v = project_payload.get(key)
                if isinstance(v, str) and v.startswith("http"):
                    return v.rstrip("/")
            # Some shapes expose a host:
            host = project_payload.get("api_host") or project_payload.get("rest_url") or project_payload.get("endpoint")
            if isinstance(host, str):
                if host.startswith("http"):
                    return host.rstrip("/")
                return f"https://{host}".rstrip("/")
        return f"https://{project_ref}.supabase.co"

    # -------------------------
    # Organizations
    # -------------------------

    async def list_organizations(self) -> List[Dict[str, Any]]:
        data = await self._http.request_json("GET", "/v1/organizations")
        return data if isinstance(data, list) else [data]  # type: ignore[return-value]

    async def get_organization(self, slug: str) -> Dict[str, Any]:
        data = await self._http.request_json("GET", f"/v1/organizations/{slug}")
        if not isinstance(data, dict):
            raise TypeError("Unexpected response type for get_organization")
        return data

    async def list_organization_projects(
        self,
        slug: str,
        *,
        page: int | None = None,
        per_page: int | None = None,
    ) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {}
        if page is not None:
            params["page"] = page
        if per_page is not None:
            params["per_page"] = per_page

        data = await self._http.request_json("GET", f"/v1/organizations/{slug}/projects", params=params or None)
        return data if isinstance(data, list) else [data]  # type: ignore[return-value]

    # -------------------------
    # API Keys (publishable/secret, legacy anon/service_role)
    # -------------------------

    async def get_api_keys(self, project_ref: str, *, reveal: bool = False) -> List[Dict[str, Any]]:
        params = {"reveal": "true"} if reveal else None
        data = await self._http.request_json("GET", f"/v1/projects/{project_ref}/api-keys", params=params)
        return data if isinstance(data, list) else [data]  # type: ignore[return-value]

    async def enable_api_key(
        self,
        project_ref: str,
        *,
        key_type: str,
        name: str = "default",
        secret_jwt_template: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        body: Dict[str, Any] = {"type": key_type, "name": name}
        if secret_jwt_template is not None:
            body["secret_jwt_template"] = secret_jwt_template

        data = await self._http.request_json("POST", f"/v1/projects/{project_ref}/api-keys", json_body=body)
        if not isinstance(data, dict):
            raise TypeError("Unexpected response type for enable_api_key")
        return data

    # -------------------------
    # Debugging: Logs + Advisors
    # -------------------------

    async def query_logs(
        self,
        project_ref: str,
        *,
        sql: str,
        iso_timestamp_start: str | None = None,
        iso_timestamp_end: str | None = None,
        extra_params: Mapping[str, Any] | None = None,
    ) -> Json:
        """
        Executes a SQL query on logs via:
          GET /v1/projects/{ref}/analytics/endpoints/logs.all

        Parameters are passed as query params, commonly:
          - sql (required)
          - iso_timestamp_start / iso_timestamp_end (optional)
        """
        params: Dict[str, Any] = {"sql": sql}
        if iso_timestamp_start is not None:
            params["iso_timestamp_start"] = iso_timestamp_start
        if iso_timestamp_end is not None:
            params["iso_timestamp_end"] = iso_timestamp_end
        if extra_params:
            params.update(dict(extra_params))

        return await self._http.request_json("GET", f"/v1/projects/{project_ref}/analytics/endpoints/logs.all", params=params)

    async def get_advisors_security(self, project_ref: str) -> Dict[str, Any]:
        data = await self._http.request_json("GET", f"/v1/projects/{project_ref}/advisors/security")
        if not isinstance(data, dict):
            raise TypeError("Unexpected response type for get_advisors_security")
        return data

    async def get_advisors(
        self,
        project_ref: str,
        *,
        categories: Sequence[str] = ("security",),
        tolerate_failures: bool = True,
    ) -> Dict[str, Any]:
        """
        Aggregates multiple advisor endpoints when available.
        Known public category (from docs): 'security'
        """
        results: Dict[str, Any] = {}
        for cat in categories:
            try:
                data = await self._http.request_json("GET", f"/v1/projects/{project_ref}/advisors/{cat}")
                results[cat] = data
            except Exception as e:
                if not tolerate_failures:
                    raise
                results[cat] = {"error": str(e)}
        return results

    # -------------------------
    # Database migrations (Management API)
    # -------------------------

    async def apply_migration_via_api(self, project_ref: str, *, name: str, query: str) -> Dict[str, Any]:
        """
        POST /v1/projects/{ref}/database/migrations
        Body: { "query": "...", "name": "..." }
        Access to this endpoint may be restricted by Supabase.
        """
        body = {"query": query, "name": name}
        data = await self._http.request_json("POST", f"/v1/projects/{project_ref}/database/migrations", json_body=body)
        if not isinstance(data, dict):
            raise TypeError("Unexpected response type for apply_migration_via_api")
        return data

    async def list_migrations_via_api(self, project_ref: str) -> Json:
        """
        Best-effort: some environments expose GET on /database/migrations, others may not.
        """
        return await self._http.request_json("GET", f"/v1/projects/{project_ref}/database/migrations")

    # -------------------------
    # Edge Functions
    # -------------------------

    async def list_edge_functions(self, project_ref: str) -> List[Dict[str, Any]]:
        data = await self._http.request_json("GET", f"/v1/projects/{project_ref}/functions")
        return data if isinstance(data, list) else [data]  # type: ignore[return-value]

    async def update_edge_function_config(
        self,
        project_ref: str,
        function_slug: str,
        config_patch: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        PATCH /v1/projects/{ref}/functions/{function_slug}
        Used for function configuration (not deployment).
        """
        data = await self._http.request_json(
            "PATCH",
            f"/v1/projects/{project_ref}/functions/{function_slug}",
            json_body=config_patch,
        )
        if not isinstance(data, dict):
            raise TypeError("Unexpected response type for update_edge_function_config")
        return data

    async def deploy_edge_function_zip(
        self,
        project_ref: str,
        *,
        slug: str,
        zip_bytes: bytes,
    ) -> Dict[str, Any]:
        """
        Deploy using:
          POST /v1/projects/{ref}/functions/deploy?slug=<slug>

        The OpenAPI indicates this endpoint exists; the exact multipart field name
        isn't always surfaced cleanly in the rendered viewer, so we send a common form:
          file=<zip>
        """
        files = {
            "file": (f"{slug}.zip", zip_bytes, "application/zip"),
        }
        data = await self._http.request_json(
            "POST",
            f"/v1/projects/{project_ref}/functions/deploy",
            params={"slug": slug},
            files=files,
        )
        if not isinstance(data, dict):
            raise TypeError("Unexpected response type for deploy_edge_function_zip")
        return data

    async def deploy_edge_function_from_files(
        self,
        project_ref: str,
        *,
        slug: str,
        files: Mapping[str, bytes],
    ) -> Dict[str, Any]:
        """
        Convenience: zip a dict of {relative_path: bytes} and deploy it.
        """
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for rel_path, content in files.items():
                # Normalize slashes for zip
                rp = rel_path.replace("\\", "/").lstrip("/")
                zf.writestr(rp, content)
        return await self.deploy_edge_function_zip(project_ref, slug=slug, zip_bytes=buf.getvalue())

    # -------------------------
    # Branching (Environments)
    # -------------------------

    async def list_branches(self, project_ref: str) -> List[Dict[str, Any]]:
        data = await self._http.request_json("GET", f"/v1/projects/{project_ref}/branches")
        return data if isinstance(data, list) else [data]  # type: ignore[return-value]

    async def create_branch(
        self,
        project_ref: str,
        *,
        branch_name: str,
        secrets: Dict[str, str] | None = None,
        git_branch: str | None = None,
        extra: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        body: Dict[str, Any] = {"branch_name": branch_name}
        if secrets is not None:
            body["secrets"] = secrets
        if git_branch is not None:
            body["git_branch"] = git_branch
        if extra:
            body.update(extra)

        data = await self._http.request_json("POST", f"/v1/projects/{project_ref}/branches", json_body=body)
        if not isinstance(data, dict):
            raise TypeError("Unexpected response type for create_branch")
        return data

    async def delete_branch(self, branch_id_or_ref: str, *, force: bool = True) -> Dict[str, Any]:
        params = {"force": force}
        data = await self._http.request_json("DELETE", f"/v1/branches/{branch_id_or_ref}", params=params)
        if not isinstance(data, dict):
            # Some deletes return empty or non-dict
            return {"result": data}
        return data

    async def merge_branch(self, branch_id_or_ref: str, *, body: Dict[str, Any] | None = None) -> Dict[str, Any]:
        data = await self._http.request_json(
            "POST",
            f"/v1/branches/{branch_id_or_ref}/merge",
            json_body=body or {},
        )
        if not isinstance(data, dict):
            raise TypeError("Unexpected response type for merge_branch")
        return data

    async def reset_branch(self, branch_id_or_ref: str, *, body: Dict[str, Any] | None = None) -> Dict[str, Any]:
        data = await self._http.request_json(
            "POST",
            f"/v1/branches/{branch_id_or_ref}/reset",
            json_body=body or {},
        )
        if not isinstance(data, dict):
            raise TypeError("Unexpected response type for reset_branch")
        return data

    async def rebase_branch(self, branch_id_or_ref: str, *, body: Dict[str, Any] | None = None) -> Dict[str, Any]:
        """
        The public OpenAPI exposes POST /v1/branches/{branch_id_or_ref}/push.
        In the MCP surface, this corresponds to "rebase" semantics (bring branch up to date).
        """
        data = await self._http.request_json(
            "POST",
            f"/v1/branches/{branch_id_or_ref}/push",
            json_body=body or {},
        )
        if not isinstance(data, dict):
            raise TypeError("Unexpected response type for rebase_branch")
        return data

    async def restore_branch(self, branch_id_or_ref: str) -> Dict[str, Any]:
        data = await self._http.request_json("POST", f"/v1/branches/{branch_id_or_ref}/restore")
        if not isinstance(data, dict):
            raise TypeError("Unexpected response type for restore_branch")
        return data

    # -------------------------
    # Storage config (Management API)
    # -------------------------

    async def get_storage_config(self, project_ref: str) -> Dict[str, Any]:
        data = await self._http.request_json("GET", f"/v1/projects/{project_ref}/config/storage")
        if not isinstance(data, dict):
            raise TypeError("Unexpected response type for get_storage_config")
        return data

    async def update_storage_config(self, project_ref: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        data = await self._http.request_json("PATCH", f"/v1/projects/{project_ref}/config/storage", json_body=patch)
        if not isinstance(data, dict):
            raise TypeError("Unexpected response type for update_storage_config")
        return data
