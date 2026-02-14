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
    async def list_edge_functions(
        project_ref: Optional[str] = None,
        ctx: Context = None,  # type: ignore[assignment]
    ) -> Dict[str, Any]:
        """
        Lista Edge Functions del proyecto.
        """
        if ctx is None:
            raise RuntimeError("Context injection failed")
        app = get_app(ctx)
        assert_tool_enabled(app, tool_name="list_edge_functions")

        ref = resolve_project_ref(app, provided=project_ref, tool_name="list_edge_functions")
        items = await app.mgmt.list_edge_functions(project_ref=ref)
        return {"project_ref": ref, "functions": items}

    @mcp.tool()
    async def get_edge_function(
        name: str,
        project_ref: Optional[str] = None,
        ctx: Context = None,  # type: ignore[assignment]
    ) -> Dict[str, Any]:
        """
        Obtiene detalles/contenido de una Edge Function.
        """
        if ctx is None:
            raise RuntimeError("Context injection failed")
        app = get_app(ctx)
        assert_tool_enabled(app, tool_name="get_edge_function")

        ref = resolve_project_ref(app, provided=project_ref, tool_name="get_edge_function")
        fn = await app.mgmt.get_edge_function(project_ref=ref, name=name)
        return {"project_ref": ref, "function": fn}

    @mcp.tool()
    async def deploy_edge_function(
        name: str,
        files: Dict[str, str],
        project_ref: Optional[str] = None,
        verify_jwt: Optional[bool] = None,
        import_map: Optional[str] = None,
        cost_id: Optional[str] = None,
        ctx: Context = None,  # type: ignore[assignment]
    ) -> Dict[str, Any]:
        """
        Despliega una Edge Function (mutante; se deshabilita en read_only).
        'files' es un mapping { "path/filename.ts": "<contenido>" }.
        """
        if ctx is None:
            raise RuntimeError("Context injection failed")
        app = get_app(ctx)
        assert_tool_enabled(app, tool_name="deploy_edge_function")
        assert_not_read_only(app, tool_name="deploy_edge_function")

        ref = resolve_project_ref(app, provided=project_ref, tool_name="deploy_edge_function")

        payload: Dict[str, Any] = {"name": name, "files": files}
        if verify_jwt is not None:
            payload["verify_jwt"] = verify_jwt
        if import_map is not None:
            payload["import_map"] = import_map
        if cost_id is not None:
            payload["cost_id"] = cost_id

        result = await app.mgmt.deploy_edge_function(project_ref=ref, payload=payload)
        return {"project_ref": ref, "result": result}
