# clients/postgres.py
from __future__ import annotations

import datetime as _dt
import decimal
import json
import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

try:
    import asyncpg  # type: ignore
except Exception:  # pragma: no cover
    asyncpg = None  # type: ignore


class PostgresError(RuntimeError):
    pass


_MUTATING_SQL_RE = re.compile(
    r"""
    \b(
        insert|update|delete|merge|upsert|
        alter|drop|create|truncate|
        grant|revoke|
        vacuum|analyze|
        comment|reindex|
        refresh|cluster|
        copy|
        call|do|
        set\s+role|reset\s+role
    )\b
    """,
    re.IGNORECASE | re.VERBOSE,
)


def is_mutating_sql(sql: str) -> bool:
    # Remove SQL comments (best-effort) to avoid false positives in commented text
    s = re.sub(r"--.*?$", "", sql, flags=re.MULTILINE)
    s = re.sub(r"/\*.*?\*/", "", s, flags=re.DOTALL)
    return bool(_MUTATING_SQL_RE.search(s))


def _jsonable(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (str, int, float, bool)):
        return v
    if isinstance(v, (decimal.Decimal,)):
        return float(v)
    if isinstance(v, (_dt.datetime, _dt.date, _dt.time)):
        # ISO, preserving tz if present
        try:
            return v.isoformat()
        except Exception:
            return str(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        # Avoid dumping raw binary
        return f"<{type(v).__name__} len={len(v)}>"
    if isinstance(v, dict):
        return {str(k): _jsonable(val) for k, val in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [_jsonable(x) for x in v]
    return str(v)


@dataclass
class PostgresClient:
    """
    Async Postgres client (asyncpg) with optional read-only pool.

    This is intended to back MCP tools:
      - execute_sql
      - list_tables
      - list_extensions
      - list_migrations
      - apply_migration (fallback if Management API endpoint isn't available)
    """

    dsn_readwrite: str
    dsn_readonly: str | None = None
    min_size: int = 1
    max_size: int = 5

    def __post_init__(self) -> None:
        if asyncpg is None:
            raise PostgresError(
                "asyncpg is not installed. Add it to your dependencies (pip install asyncpg)."
            )
        self._pool_rw: Any = None
        self._pool_ro: Any = None

    async def connect(self) -> None:
        if self._pool_rw is None:
            self._pool_rw = await asyncpg.create_pool(
                dsn=self.dsn_readwrite,
                min_size=self.min_size,
                max_size=self.max_size,
            )
        if self.dsn_readonly and self._pool_ro is None:
            self._pool_ro = await asyncpg.create_pool(
                dsn=self.dsn_readonly,
                min_size=self.min_size,
                max_size=self.max_size,
            )

    async def aclose(self) -> None:
        if self._pool_rw is not None:
            await self._pool_rw.close()
            self._pool_rw = None
        if self._pool_ro is not None:
            await self._pool_ro.close()
            self._pool_ro = None

    def _pick_pool(self, *, read_only: bool) -> Any:
        if read_only and self._pool_ro is not None:
            return self._pool_ro
        return self._pool_rw

    async def execute_sql(
        self,
        sql: str,
        *,
        args: Sequence[Any] | None = None,
        read_only: bool = False,
        enforce_read_only: bool = True,
        statement_timeout_ms: int | None = None,
        max_rows: int = 5000,
    ) -> Dict[str, Any]:
        """
        Executes SQL.
        If the statement returns rows -> returns {columns, rows}.
        Else -> returns {rowcount} (best-effort).
        """
        await self.connect()

        if read_only and enforce_read_only and is_mutating_sql(sql):
            raise PostgresError("Read-only mode: mutating SQL is not allowed.")

        pool = self._pick_pool(read_only=read_only)
        args = list(args) if args is not None else []

        async with pool.acquire() as conn:
            # Optional statement timeout for safety
            if statement_timeout_ms is not None:
                await conn.execute("SET LOCAL statement_timeout = $1", int(statement_timeout_ms))

            # Determine if query returns rows:
            # asyncpg doesn't expose parse info easily; we try fetch for SELECT/WITH/SHOW/EXPLAIN,
            # otherwise execute.
            normalized = sql.lstrip().lower()
            returns_rows = normalized.startswith(("select", "with", "show", "explain", "values"))

            if returns_rows:
                records = await conn.fetch(sql, *args)
                # Column names
                cols: List[str] = []
                if records:
                    cols = list(records[0].keys())

                rows: List[Dict[str, Any]] = []
                for r in records[:max_rows]:
                    rows.append({k: _jsonable(r.get(k)) for k in r.keys()})
                return {"columns": cols, "rows": rows, "truncated": len(records) > max_rows}

            # Non-row statements
            status: str = await conn.execute(sql, *args)
            # status looks like "INSERT 0 1" or "UPDATE 3"
            rowcount = None
            parts = status.split()
            if parts and parts[-1].isdigit():
                rowcount = int(parts[-1])

            return {"status": status, "rowcount": rowcount}

    # -------------------------
    # Introspection helpers
    # -------------------------

    async def list_extensions(self, *, read_only: bool = True) -> List[Dict[str, Any]]:
        sql = """
        select extname as name, extversion as version
        from pg_extension
        order by extname
        """
        out = await self.execute_sql(sql, read_only=read_only, enforce_read_only=True)
        return out.get("rows", [])

    async def list_tables(
        self,
        *,
        schemas: Sequence[str] | None = None,
        include_views: bool = False,
        read_only: bool = True,
    ) -> List[Dict[str, Any]]:
        await self.connect()

        schema_filter = ""
        args: List[Any] = []
        if schemas:
            schema_filter = "and t.table_schema = any($1::text[])"
            args.append(list(schemas))

        kinds = ["BASE TABLE"]
        if include_views:
            kinds.append("VIEW")

        sql = f"""
        with tables as (
          select
            t.table_schema,
            t.table_name,
            t.table_type
          from information_schema.tables t
          where t.table_schema not in ('pg_catalog', 'information_schema')
            and t.table_type = any(${{KIND_PARAM}}::text[])
            {schema_filter}
        ),
        cols as (
          select
            c.table_schema,
            c.table_name,
            json_agg(json_build_object(
              'column_name', c.column_name,
              'data_type', c.data_type,
              'udt_name', c.udt_name,
              'is_nullable', c.is_nullable,
              'column_default', c.column_default,
              'ordinal_position', c.ordinal_position
            ) order by c.ordinal_position) as columns
          from information_schema.columns c
          join tables t
            on t.table_schema = c.table_schema
           and t.table_name = c.table_name
          group by c.table_schema, c.table_name
        )
        select
          t.table_schema,
          t.table_name,
          t.table_type,
          coalesce(cols.columns, '[]'::json) as columns
        from tables t
        left join cols on cols.table_schema = t.table_schema and cols.table_name = t.table_name
        order by t.table_schema, t.table_name
        """.replace("${KIND_PARAM}", "1")

        # We need the kinds param as first argument; if schemas present, it becomes $2.
        # Simplify by composing args carefully.
        final_args: List[Any] = [kinds]
        final_args.extend(args)

        res = await self.execute_sql(sql, args=final_args, read_only=read_only, enforce_read_only=True)
        rows = res.get("rows", [])
        # columns is json already; asyncpg yields dict/list
        for r in rows:
            r["columns"] = _jsonable(r.get("columns"))
        return rows

    async def list_migrations(self, *, read_only: bool = True) -> List[Dict[str, Any]]:
        """
        Best-effort read of common Supabase migration tables, falling back to empty list.

        Supabase often stores migrations under schema `supabase_migrations`.
        """
        await self.connect()

        candidates = [
            ("supabase_migrations", "schema_migrations"),
            ("supabase_migrations", "migrations"),
            ("public", "schema_migrations"),
            ("public", "migrations"),
        ]

        async with self._pick_pool(read_only=read_only).acquire() as conn:
            for schema, table in candidates:
                exists = await conn.fetchval(
                    """
                    select exists(
                      select 1
                      from information_schema.tables
                      where table_schema = $1 and table_name = $2
                    )
                    """,
                    schema,
                    table,
                )
                if not exists:
                    continue

                # Try to select common columns
                cols = await conn.fetch(
                    """
                    select column_name
                    from information_schema.columns
                    where table_schema = $1 and table_name = $2
                    order by ordinal_position
                    """,
                    schema,
                    table,
                )
                colnames = [c["column_name"] for c in cols]
                # Prefer a limited subset if known
                preferred = [c for c in ("version", "name", "inserted_at", "executed_at", "checksum") if c in colnames]
                select_cols = preferred if preferred else colnames[:10]
                if not select_cols:
                    return []

                q = f'select {", ".join(select_cols)} from "{schema}"."{table}" order by 1 desc limit 200'
                recs = await conn.fetch(q)
                out: List[Dict[str, Any]] = []
                for r in recs:
                    out.append({k: _jsonable(r.get(k)) for k in r.keys()})
                return out

        return []

    async def apply_migration(
        self,
        *,
        name: str,
        query: str,
        schema: str = "mcp_schema_migrations",
        table: str = "migrations",
        read_only: bool = False,
    ) -> Dict[str, Any]:
        """
        Fallback migration runner:
          - creates schema/table if needed
          - runs query in a transaction
          - records (name, applied_at)

        NOTE: The official Supabase Management endpoint may create migrations under supabase_migrations.
        This is a pragmatic fallback for self-hosted/local mode.
        """
        if read_only:
            raise PostgresError("Read-only mode: apply_migration is not allowed.")

        await self.connect()
        pool = self._pick_pool(read_only=False)

        async with pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(f'create schema if not exists "{schema}"')
                await conn.execute(
                    f"""
                    create table if not exists "{schema}"."{table}" (
                      id bigserial primary key,
                      name text not null,
                      applied_at timestamptz not null default now()
                    )
                    """
                )
                # Run migration
                await conn.execute(query)
                await conn.execute(
                    f'insert into "{schema}"."{table}" (name) values ($1)',
                    name,
                )

        return {"ok": True, "name": name}
