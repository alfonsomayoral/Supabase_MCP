from __future__ import annotations

from typing import Any, Dict

from mcp.server.fastmcp import Context, FastMCP

from . import assert_tool_enabled, get_app


def register(mcp: FastMCP) -> None:
    @mcp.tool()
    async def search_docs(query: str, limit: int = 5, ctx: Context = None) -> Dict[str, Any]:  # type: ignore[assignment]
        """
        Busca en la documentación de Supabase (Knowledge Base).
        Nota: limita 'limit' para evitar respuestas enormes en clientes MCP.
        """
        if ctx is None:
            raise RuntimeError("Context injection failed")
        app = get_app(ctx)
        assert_tool_enabled(app, tool_name="search_docs")

        limit = max(1, min(int(limit), 10))
        results = await app.docs.search_docs(query=query, limit=limit)

        return {
            "query": query,
            "limit": limit,
            "results": results,
        }
