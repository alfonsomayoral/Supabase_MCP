from __future__ import annotations

from typing import Any, Dict, Optional

from mcp.server.fastmcp import Context, FastMCP

from . import assert_tool_enabled, get_app, resolve_project_ref


def register(mcp: FastMCP) -> None:
    @mcp.tool()
    async def get_logs(
        project_ref: Optional[str] = None,
        service: Optional[str] = None,
        # ISO8601 recomendado (string)
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        limit: int = 200,
        ctx: Context = None,  # type: ignore[assignment]
    ) -> Dict[str, Any]:
        """
        Obtiene logs del proyecto (Debugging).
        """
        if ctx is None:
            raise RuntimeError("Context injection failed")
        app = get_app(ctx)
        assert_tool_enabled(app, tool_name="get_logs")

        ref = resolve_project_ref(app, provided=project_ref, tool_name="get_logs")
        limit = max(1, min(int(limit), 1000))

        payload: Dict[str, Any] = {"limit": limit}
        if service:
            payload["service"] = service
        if start_time:
            payload["start_time"] = start_time
        if end_time:
            payload["end_time"] = end_time

        logs = await app.mgmt.get_logs(project_ref=ref, payload=payload)
        return {"project_ref": ref, "logs": logs}

    @mcp.tool()
    async def get_advisors(
        project_ref: Optional[str] = None,
        ctx: Context = None,  # type: ignore[assignment]
    ) -> Dict[str, Any]:
        """
        Obtiene advisors/recomendaciones del proyecto (Debugging).
        """
        if ctx is None:
            raise RuntimeError("Context injection failed")
        app = get_app(ctx)
        assert_tool_enabled(app, tool_name="get_advisors")

        ref = resolve_project_ref(app, provided=project_ref, tool_name="get_advisors")
        advisors = await app.mgmt.get_advisors(project_ref=ref)
        return {"project_ref": ref, "advisors": advisors}
