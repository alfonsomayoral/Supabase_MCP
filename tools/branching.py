from __future__ import annotations

from typing import Any, Dict, Optional

from mcp.server.fastmcp import Context, FastMCP

from . import (
    assert_not_read_only,
    assert_tool_enabled,
    get_app,
    resolve_project_ref,
    require_cost_confirmation,
)


def register(mcp: FastMCP) -> None:
    @mcp.tool()
    async def create_branch(
        name: str,
        project_ref: Optional[str] = None,
        parent_branch_id: Optional[str] = None,
        cost_id: Optional[str] = None,
        ctx: Context = None,  # type: ignore[assignment]
    ) -> Dict[str, Any]:
        """
        Crea una rama de DB (mutante; se deshabilita en read_only).
        Puede requerir confirmación previa de coste.
        """
        if ctx is None:
            raise RuntimeError("Context injection failed")
        app = get_app(ctx)
        assert_tool_enabled(app, tool_name="create_branch")
        assert_not_read_only(app, tool_name="create_branch")

        ref = resolve_project_ref(app, provided=project_ref, tool_name="create_branch")

        await require_cost_confirmation(app, cost_id=cost_id, action="create_branch")

        payload: Dict[str, Any] = {"name": name}
        if parent_branch_id:
            payload["parent_branch_id"] = parent_branch_id

        branch = await app.mgmt.create_branch(project_ref=ref, payload=payload)
        return {"project_ref": ref, "branch": branch}

    @mcp.tool()
    async def list_branches(
        project_ref: Optional[str] = None,
        ctx: Context = None,  # type: ignore[assignment]
    ) -> Dict[str, Any]:
        """
        Lista ramas de DB del proyecto.
        """
        if ctx is None:
            raise RuntimeError("Context injection failed")
        app = get_app(ctx)
        assert_tool_enabled(app, tool_name="list_branches")

        ref = resolve_project_ref(app, provided=project_ref, tool_name="list_branches")
        branches = await app.mgmt.list_branches(project_ref=ref)
        return {"project_ref": ref, "branches": branches}

    @mcp.tool()
    async def delete_branch(
        branch_id: str,
        project_ref: Optional[str] = None,
        ctx: Context = None,  # type: ignore[assignment]
    ) -> Dict[str, Any]:
        """
        Borra una rama (mutante; se deshabilita en read_only).
        """
        if ctx is None:
            raise RuntimeError("Context injection failed")
        app = get_app(ctx)
        assert_tool_enabled(app, tool_name="delete_branch")
        assert_not_read_only(app, tool_name="delete_branch")

        ref = resolve_project_ref(app, provided=project_ref, tool_name="delete_branch")
        result = await app.mgmt.delete_branch(project_ref=ref, branch_id=branch_id)
        return {"project_ref": ref, "result": result}

    @mcp.tool()
    async def merge_branch(
        source_branch_id: str,
        target_branch_id: str,
        project_ref: Optional[str] = None,
        ctx: Context = None,  # type: ignore[assignment]
    ) -> Dict[str, Any]:
        """
        Mergea source -> target (mutante; se deshabilita en read_only).
        """
        if ctx is None:
            raise RuntimeError("Context injection failed")
        app = get_app(ctx)
        assert_tool_enabled(app, tool_name="merge_branch")
        assert_not_read_only(app, tool_name="merge_branch")

        ref = resolve_project_ref(app, provided=project_ref, tool_name="merge_branch")
        payload: Dict[str, Any] = {
            "source_branch_id": source_branch_id,
            "target_branch_id": target_branch_id,
        }
        result = await app.mgmt.merge_branch(project_ref=ref, payload=payload)
        return {"project_ref": ref, "result": result}

    @mcp.tool()
    async def reset_branch(
        branch_id: str,
        project_ref: Optional[str] = None,
        to_commit: Optional[str] = None,
        ctx: Context = None,  # type: ignore[assignment]
    ) -> Dict[str, Any]:
        """
        Resetea una rama (mutante; se deshabilita en read_only).
        """
        if ctx is None:
            raise RuntimeError("Context injection failed")
        app = get_app(ctx)
        assert_tool_enabled(app, tool_name="reset_branch")
        assert_not_read_only(app, tool_name="reset_branch")

        ref = resolve_project_ref(app, provided=project_ref, tool_name="reset_branch")
        payload: Dict[str, Any] = {"branch_id": branch_id}
        if to_commit:
            payload["to_commit"] = to_commit

        result = await app.mgmt.reset_branch(project_ref=ref, payload=payload)
        return {"project_ref": ref, "result": result}

    @mcp.tool()
    async def rebase_branch(
        branch_id: str,
        onto_branch_id: str,
        project_ref: Optional[str] = None,
        ctx: Context = None,  # type: ignore[assignment]
    ) -> Dict[str, Any]:
        """
        Rebase branch_id onto onto_branch_id (mutante; se deshabilita en read_only).
        """
        if ctx is None:
            raise RuntimeError("Context injection failed")
        app = get_app(ctx)
        assert_tool_enabled(app, tool_name="rebase_branch")
        assert_not_read_only(app, tool_name="rebase_branch")

        ref = resolve_project_ref(app, provided=project_ref, tool_name="rebase_branch")
        payload: Dict[str, Any] = {"branch_id": branch_id, "onto_branch_id": onto_branch_id}
        result = await app.mgmt.rebase_branch(project_ref=ref, payload=payload)
        return {"project_ref": ref, "result": result}
