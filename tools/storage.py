from __future__ import annotations

from typing import Any, Dict, Optional

from mcp.server.fastmcp import Context, FastMCP

from . import (
    assert_not_read_only,
    assert_tool_enabled,
    get_app,
    resolve_project_ref,
)


def register(mcp: FastMCP) -> None:
    @mcp.tool()
    async def list_storage_buckets(
        project_ref: Optional[str] = None,
        ctx: Context = None,  # type: ignore[assignment]
    ) -> Dict[str, Any]:
        """
        Lista buckets de Storage.
        (El grupo Storage suele estar deshabilitado por defecto en Supabase MCP.)
        """
        if ctx is None:
            raise RuntimeError("Context injection failed")
        app = get_app(ctx)
        assert_tool_enabled(app, tool_name="list_storage_buckets")

        ref = resolve_project_ref(app, provided=project_ref, tool_name="list_storage_buckets")
        buckets = await app.mgmt.list_storage_buckets(project_ref=ref)
        return {"project_ref": ref, "buckets": buckets}

    @mcp.tool()
    async def get_storage_config(
        project_ref: Optional[str] = None,
        ctx: Context = None,  # type: ignore[assignment]
    ) -> Dict[str, Any]:
        """
        Obtiene configuración de Storage del proyecto.
        """
        if ctx is None:
            raise RuntimeError("Context injection failed")
        app = get_app(ctx)
        assert_tool_enabled(app, tool_name="get_storage_config")

        ref = resolve_project_ref(app, provided=project_ref, tool_name="get_storage_config")
        config = await app.mgmt.get_storage_config(project_ref=ref)
        return {"project_ref": ref, "config": config}

    @mcp.tool()
    async def update_storage_config(
        config: Dict[str, Any],
        project_ref: Optional[str] = None,
        ctx: Context = None,  # type: ignore[assignment]
    ) -> Dict[str, Any]:
        """
        Actualiza configuración de Storage (mutante; se deshabilita en read_only).
        """
        if ctx is None:
            raise RuntimeError("Context injection failed")
        app = get_app(ctx)
        assert_tool_enabled(app, tool_name="update_storage_config")
        assert_not_read_only(app, tool_name="update_storage_config")

        ref = resolve_project_ref(app, provided=project_ref, tool_name="update_storage_config")
        result = await app.mgmt.update_storage_config(project_ref=ref, payload=config)
        return {"project_ref": ref, "result": result}
