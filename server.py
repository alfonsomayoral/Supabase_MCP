from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

import httpx
from mcp.server.fastmcp import FastMCP
from supabase import Client, create_client

# ── Config ───────────────────────────────────────────────────────────────────

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_SERVICE_KEY = os.environ["SUPABASE_SERVICE_KEY"]
SUPABASE_ACCESS_TOKEN = os.environ["SUPABASE_ACCESS_TOKEN"]
SUPABASE_PROJECT_REF = os.environ["SUPABASE_PROJECT_REF"]

MANAGEMENT_API = "https://api.supabase.com"

# ── Clients ───────────────────────────────────────────────────────────────────

supabase: Client = create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)

mcp = FastMCP("supabase")

# ── Tools ─────────────────────────────────────────────────────────────────────

@mcp.tool()
async def list_tables() -> Dict[str, Any]:
    """List all tables and their columns in the public schema."""
    async with httpx.AsyncClient() as http:
        r = await http.post(
            f"{MANAGEMENT_API}/v1/projects/{SUPABASE_PROJECT_REF}/database/query",
            headers={"Authorization": f"Bearer {SUPABASE_ACCESS_TOKEN}"},
            json={"query": """
                SELECT
                    t.table_name,
                    array_agg(c.column_name || ' ' || c.data_type ORDER BY c.ordinal_position) AS columns
                FROM information_schema.tables t
                JOIN information_schema.columns c
                    ON c.table_name = t.table_name AND c.table_schema = t.table_schema
                WHERE t.table_schema = 'public' AND t.table_type = 'BASE TABLE'
                GROUP BY t.table_name
                ORDER BY t.table_name
            """},
        )
        r.raise_for_status()
        return {"tables": r.json()}


@mcp.tool()
async def execute_sql(query: str) -> Dict[str, Any]:
    """Execute any SQL query against the database."""
    async with httpx.AsyncClient() as http:
        r = await http.post(
            f"{MANAGEMENT_API}/v1/projects/{SUPABASE_PROJECT_REF}/database/query",
            headers={"Authorization": f"Bearer {SUPABASE_ACCESS_TOKEN}"},
            json={"query": query},
        )
        r.raise_for_status()
        return {"result": r.json()}


@mcp.tool()
def select(
    table: str,
    columns: str = "*",
    filters: Optional[Dict[str, Any]] = None,
    limit: int = 100,
) -> Dict[str, Any]:
    """Query a table. filters is a dict of column:value pairs for equality checks."""
    q = supabase.table(table).select(columns).limit(limit)
    if filters:
        for col, val in filters.items():
            q = q.eq(col, val)
    result = q.execute()
    return {"table": table, "rows": result.data, "count": len(result.data)}


@mcp.tool()
def insert(
    table: str,
    data: Dict[str, Any] | List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Insert one or more rows into a table."""
    result = supabase.table(table).insert(data).execute()
    return {"table": table, "inserted": result.data}


@mcp.tool()
def update(
    table: str,
    data: Dict[str, Any],
    match: Dict[str, Any],
) -> Dict[str, Any]:
    """Update rows in a table. match is a dict of column:value pairs to identify which rows to update."""
    q = supabase.table(table).update(data)
    for col, val in match.items():
        q = q.eq(col, val)
    result = q.execute()
    return {"table": table, "updated": result.data}


@mcp.tool()
def delete(
    table: str,
    match: Dict[str, Any],
) -> Dict[str, Any]:
    """Delete rows from a table. match is a dict of column:value pairs."""
    q = supabase.table(table).delete()
    for col, val in match.items():
        q = q.eq(col, val)
    result = q.execute()
    return {"table": table, "deleted": result.data}
