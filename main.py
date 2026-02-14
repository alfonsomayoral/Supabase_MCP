from __future__ import annotations

import argparse
import sys
from typing import Optional

from .config import ConfigOverrides, _parse_csv_set  # reuse interno
from .server import create_asgi_app, create_mcp


def _build_overrides_from_args(args: argparse.Namespace) -> ConfigOverrides:
    features = _parse_csv_set(args.features) if args.features else None
    return ConfigOverrides(
        read_only=args.read_only if args.read_only is not None else None,
        project_ref=args.project_ref if args.project_ref else None,
        features=features,
    )


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="supabase-mcp", description="Supabase MCP server (Python)")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http", "sse"],
        default="stdio",
        help="Transporte MCP (stdio recomendado para local; streamable-http para remoto).",
    )

    # Overrides estilo CLI (además de env)
    parser.add_argument("--read-only", dest="read_only", action="store_true", help="Activa modo read-only.")
    parser.add_argument("--read-write", dest="read_only", action="store_false", help="Desactiva modo read-only.")
    parser.set_defaults(read_only=None)

    parser.add_argument("--project-ref", type=str, default=None, help="Scope a un project ref (project-scoped mode).")
    parser.add_argument("--features", type=str, default=None, help="Feature groups CSV, ej: database,docs")

    # HTTP run params (si tu FastMCP los usa vía settings/kwargs)
    parser.add_argument("--mount-path", type=str, default=None, help="Path ASGI para montar MCP, ej: /mcp")
    parser.add_argument("--host", type=str, default=None, help="Host bind (si aplica).")
    parser.add_argument("--port", type=int, default=None, help="Port bind (si aplica).")

    args = parser.parse_args(argv)

    overrides = _build_overrides_from_args(args)

    # Creamos servidor MCP
    mcp = create_mcp(overrides=overrides)

    # Ajuste runtime de mount/host/port si se soporta
    try:
        if args.mount_path and getattr(mcp, "settings", None) is not None:
            mcp.settings.mount_path = args.mount_path
        if args.host and getattr(mcp, "settings", None) is not None:
            mcp.settings.host = args.host
        if args.port and getattr(mcp, "settings", None) is not None:
            mcp.settings.port = args.port
    except Exception:
        pass

    if args.transport == "stdio":
        mcp.run()
        return 0

    if args.transport in {"streamable-http", "sse"}:
        # Opción A: usar mcp.run(...) directamente
        try:
            if args.transport == "streamable-http":
                mcp.run(transport="streamable-http", mount_path=getattr(mcp.settings, "mount_path", "/mcp"))
            else:
                mcp.run(transport="sse", mount_path=getattr(mcp.settings, "mount_path", "/sse"))
            return 0
        except Exception:
            # Opción B: montar ASGI y ejecutar con uvicorn
            try:
                import uvicorn
            except Exception as e:
                raise RuntimeError(
                    "Para HTTP via ASGI necesitas uvicorn instalado, o que mcp.run() funcione en tu versión."
                ) from e

            app = create_asgi_app(overrides=overrides)
            host = args.host or "127.0.0.1"
            port = args.port or 8000
            uvicorn.run(app, host=host, port=port)
            return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
