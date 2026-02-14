"""
Supabase MCP Server (Python)

Paquete principal para exponer herramientas (tools) de Supabase a través de MCP.

Estructura recomendada:
- supabase_mcp/: configuración, seguridad, gating y servidor
- clients/: clientes HTTP/DB
- tools/: declaración de tools agrupadas por feature group
"""

from __future__ import annotations

from .config import Config, ConfigOverrides, load_config
from .server import create_asgi_app, create_mcp

__all__ = [
    "Config",
    "ConfigOverrides",
    "load_config",
    "create_mcp",
    "create_asgi_app",
]

__version__ = "0.1.0"
