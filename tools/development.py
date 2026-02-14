from __future__ import annotations

from typing import Any, Dict, List, Optional

from mcp.server.fastmcp import Context, FastMCP

from . import assert_tool_enabled, get_app, resolve_project_ref


def _pg_type_to_ts(pg_type: str) -> str:
    t = (pg_type or "").lower()
    if any(x in t for x in ["int", "numeric", "real", "double", "decimal", "float"]):
        return "number"
    if any(x in t for x in ["bool"]):
        return "boolean"
    if any(x in t for x in ["json", "jsonb"]):
        return "any"
    if any(x in t for x in ["timestamp", "date", "time"]):
        # Supabase types suelen ser string ISO
        return "string"
    if any(x in t for x in ["uuid"]):
        return "string"
    if any(x in t for x in ["text", "char", "varchar", "citext"]):
        return "string"
    if any(x in t for x in ["bytea"]):
        return "string"
    return "any"


def _escape_ts_key(key: str) -> str:
    # Si no es un identificador TS seguro, lo ponemos como string key.
    if key.isidentifier() and not key[0].isdigit():
        return key
    return f'"{key}"'


def register(mcp: FastMCP) -> None:
    @mcp.tool()
    async def get_project_url(
        project_ref: Optional[str] = None,
        ctx: Context = None,  # type: ignore[assignment]
    ) -> Dict[str, Any]:
        """
        Devuelve el URL base del proyecto (p.ej. https://<ref>.supabase.co).
        """
        if ctx is None:
            raise RuntimeError("Context injection failed")
        app = get_app(ctx)
        assert_tool_enabled(app, tool_name="get_project_url")

        ref = resolve_project_ref(app, provided=project_ref, tool_name="get_project_url")
        url = await app.mgmt.get_project_url(project_ref=ref)
        return {"project_ref": ref, "url": url}

    @mcp.tool()
    async def get_publishable_keys(
        project_ref: Optional[str] = None,
        ctx: Context = None,  # type: ignore[assignment]
    ) -> Dict[str, Any]:
        """
        Devuelve claves publicables del proyecto (anon/publishable).
        """
        if ctx is None:
            raise RuntimeError("Context injection failed")
        app = get_app(ctx)
        assert_tool_enabled(app, tool_name="get_publishable_keys")

        ref = resolve_project_ref(
            app, provided=project_ref, tool_name="get_publishable_keys"
        )
        keys = await app.mgmt.get_publishable_keys(project_ref=ref)
        return {"project_ref": ref, "keys": keys}

    @mcp.tool()
    async def generate_typescript_types(
        schemas: Optional[List[str]] = None,
        project_ref: Optional[str] = None,
        ctx: Context = None,  # type: ignore[assignment]
    ) -> Dict[str, Any]:
        """
        Genera tipos TypeScript para el esquema de la DB.
        Implementación:
          - Si mgmt.generate_typescript_types existe y está implementado, úsalo.
          - Si no, genera tipos básicos desde list_tables (si incluye columnas).
        """
        if ctx is None:
            raise RuntimeError("Context injection failed")
        app = get_app(ctx)
        assert_tool_enabled(app, tool_name="generate_typescript_types")

        ref = resolve_project_ref(
            app, provided=project_ref, tool_name="generate_typescript_types"
        )
        schemas_to_use = schemas or ["public"]

        # Intento 1: delegar a API/servicio si existe
        try:
            payload: Dict[str, Any] = {"schemas": list(schemas_to_use)}
            out = await app.mgmt.generate_typescript_types(project_ref=ref, payload=payload)
            return {"project_ref": ref, "schemas": list(schemas_to_use), "types": out}
        except Exception:
            # Fallback: construir desde introspección de tablas/columnas
            pass

        tables = await app.pg.list_tables(schemas=schemas_to_use)

        # Esperamos que `tables` venga en un formato con columnas.
        # Si no, devolvemos un mensaje explicativo.
        if not isinstance(tables, list):
            raise RuntimeError("list_tables no devolvió una lista; no se puede generar types.")

        lines: List[str] = []
        lines.append("export type Json = string | number | boolean | null | { [key: string]: Json } | Json[];")
        lines.append("")
        lines.append("export interface Database {")
        for schema_obj in tables:
            schema_name = schema_obj.get("schema") or schema_obj.get("schema_name") or None
            if not schema_name:
                continue
            lines.append(f"  {_escape_ts_key(schema_name)}: {{")
            lines.append("    Tables: {")
            for table in schema_obj.get("tables", []):
                table_name = table.get("name") or table.get("table_name")
                if not table_name:
                    continue
                lines.append(f"      {_escape_ts_key(table_name)}: {{")
                # Row type
                lines.append("        Row: {")
                for col in table.get("columns", []):
                    col_name = col.get("name") or col.get("column_name")
                    col_type = col.get("type") or col.get("data_type") or "any"
                    nullable = bool(col.get("nullable", False) or col.get("is_nullable") == "YES")
                    ts_type = _pg_type_to_ts(str(col_type))
                    if nullable:
                        ts_type = f"{ts_type} | null"
                    lines.append(f"          {_escape_ts_key(str(col_name))}: {ts_type};")
                lines.append("        }")
                # Insert/Update simplificados
                lines.append("        Insert: { [key: string]: any }")
                lines.append("        Update: { [key: string]: any }")
                lines.append("      }")
            lines.append("    }")
            lines.append("    Views: { [key: string]: any }")
            lines.append("    Functions: { [key: string]: any }")
            lines.append("    Enums: { [key: string]: any }")
            lines.append("    CompositeTypes: { [key: string]: any }")
            lines.append("  }")
        lines.append("}")
        ts = "\n".join(lines)

        return {"project_ref": ref, "schemas": list(schemas_to_use), "types": ts}
