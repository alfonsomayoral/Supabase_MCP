from __future__ import annotations

from typing import Any, Dict, Optional, Protocol, Sequence, Set, Tuple, Literal

from mcp.server.fastmcp import Context

FeatureGroup = Literal[
    "account",
    "docs",
    "database",
    "debugging",
    "development",
    "functions",
    "storage",
    "branching",
]

# Tools mutantes que Supabase deshabilita en read-only (documentación pública).
READ_ONLY_DISABLED_TOOLS: Set[str] = {
    "apply_migration",
    "create_project",
    "pause_project",
    "restore_project",
    "deploy_edge_function",
    "create_branch",
    "delete_branch",
    "merge_branch",
    "reset_branch",
    "rebase_branch",
    "update_storage_config",
}

TOOL_TO_GROUP: Dict[str, FeatureGroup] = {
    # Account
    "list_projects": "account",
    "get_project": "account",
    "create_project": "account",
    "pause_project": "account",
    "restore_project": "account",
    "list_organizations": "account",
    "get_organization": "account",
    "get_cost": "account",
    "confirm_cost": "account",
    # Docs
    "search_docs": "docs",
    # Database
    "list_tables": "database",
    "list_extensions": "database",
    "list_migrations": "database",
    "apply_migration": "database",
    "execute_sql": "database",
    # Debugging
    "get_logs": "debugging",
    "get_advisors": "debugging",
    # Development
    "get_project_url": "development",
    "get_publishable_keys": "development",
    "generate_typescript_types": "development",
    # Functions
    "list_edge_functions": "functions",
    "get_edge_function": "functions",
    "deploy_edge_function": "functions",
    # Branching
    "create_branch": "branching",
    "list_branches": "branching",
    "delete_branch": "branching",
    "merge_branch": "branching",
    "reset_branch": "branching",
    "rebase_branch": "branching",
    # Storage
    "list_storage_buckets": "storage",
    "get_storage_config": "storage",
    "update_storage_config": "storage",
}


class ConfigLike(Protocol):
    read_only: bool
    project_ref: Optional[str]
    # Si features es None => defaults del servidor; si set => gating explícito
    features: Optional[Set[str]]


class CostConfirmerLike(Protocol):
    async def create_estimate(self, *, action: str, payload: Dict[str, Any]) -> Dict[str, Any]: ...
    async def confirm(self, *, cost_id: str) -> bool: ...
    async def is_confirmed(self, *, cost_id: str) -> bool: ...


class ManagementClientLike(Protocol):
    # Account
    async def list_projects(self) -> Any: ...
    async def get_project(self, *, project_ref: str) -> Any: ...
    async def create_project(self, *, payload: Dict[str, Any]) -> Any: ...
    async def pause_project(self, *, project_ref: str) -> Any: ...
    async def restore_project(self, *, project_ref: str) -> Any: ...
    async def list_organizations(self) -> Any: ...
    async def get_organization(self, *, organization_id: str) -> Any: ...
    async def get_logs(self, *, project_ref: str, payload: Dict[str, Any]) -> Any: ...
    async def get_advisors(self, *, project_ref: str) -> Any: ...

    # Development
    async def get_project_url(self, *, project_ref: str) -> Any: ...
    async def get_publishable_keys(self, *, project_ref: str) -> Any: ...
    async def generate_typescript_types(self, *, project_ref: str, payload: Dict[str, Any]) -> Any: ...

    # Functions
    async def list_edge_functions(self, *, project_ref: str) -> Any: ...
    async def get_edge_function(self, *, project_ref: str, name: str) -> Any: ...
    async def deploy_edge_function(self, *, project_ref: str, payload: Dict[str, Any]) -> Any: ...

    # Branching
    async def create_branch(self, *, project_ref: str, payload: Dict[str, Any]) -> Any: ...
    async def list_branches(self, *, project_ref: str) -> Any: ...
    async def delete_branch(self, *, project_ref: str, branch_id: str) -> Any: ...
    async def merge_branch(self, *, project_ref: str, payload: Dict[str, Any]) -> Any: ...
    async def reset_branch(self, *, project_ref: str, payload: Dict[str, Any]) -> Any: ...
    async def rebase_branch(self, *, project_ref: str, payload: Dict[str, Any]) -> Any: ...

    # Storage
    async def list_storage_buckets(self, *, project_ref: str) -> Any: ...
    async def get_storage_config(self, *, project_ref: str) -> Any: ...
    async def update_storage_config(self, *, project_ref: str, payload: Dict[str, Any]) -> Any: ...


class PostgresClientLike(Protocol):
    async def list_tables(self, *, schemas: Sequence[str]) -> Any: ...
    async def list_extensions(self) -> Any: ...
    async def list_migrations(self) -> Any: ...
    async def apply_migration(self, *, name: str, sql: str) -> Any: ...
    async def execute_sql(self, *, sql: str, read_only: bool) -> Any: ...


class DocsClientLike(Protocol):
    async def search_docs(self, *, query: str, limit: int) -> Any: ...


class AppContextLike(Protocol):
    config: ConfigLike
    mgmt: ManagementClientLike
    pg: PostgresClientLike
    docs: DocsClientLike
    cost: Optional[CostConfirmerLike]


def get_app(ctx: Context) -> AppContextLike:
    """
    Recupera dependencias desde lifespan_context.
    En server.py deberías setear:
      async with mcp.lifespan(app_context): ...
    """
    app = getattr(ctx, "request_context", None)
    if app is None or getattr(app, "lifespan_context", None) is None:
        raise RuntimeError(
            "App context no inicializado. Asegúrate de setear lifespan_context en el servidor."
        )
    return app.lifespan_context  # type: ignore[return-value]


def _tool_group(tool_name: str) -> FeatureGroup:
    group = TOOL_TO_GROUP.get(tool_name)
    if not group:
        raise RuntimeError(f"Tool desconocida: {tool_name}")
    return group


def assert_tool_enabled(app: AppContextLike, *, tool_name: str) -> None:
    """
    Defensa en profundidad: aunque el servidor no registre tools fuera de features,
    esto evita ejecuciones si por error quedaron registradas.
    """
    group = _tool_group(tool_name)
    features = app.config.features
    if features is not None and group not in features:
        raise PermissionError(
            f"Tool '{tool_name}' deshabilitada por features. "
            f"Grupo '{group}' no está permitido."
        )


def assert_not_read_only(app: AppContextLike, *, tool_name: str) -> None:
    if app.config.read_only and tool_name in READ_ONLY_DISABLED_TOOLS:
        raise PermissionError(
            f"Tool '{tool_name}' no está permitida en modo read_only."
        )


def assert_account_allowed(app: AppContextLike, *, tool_name: str) -> None:
    """
    En modo 'project scoped' (project_ref fijo), Supabase deshabilita tools de cuenta.
    """
    if app.config.project_ref:
        raise PermissionError(
            f"Tool '{tool_name}' no está disponible cuando el servidor está "
            f"scoped a un project_ref."
        )


def resolve_project_ref(
    app: AppContextLike, *, provided: Optional[str], tool_name: str
) -> str:
    """
    Muchos tools requieren project_ref.
    Si el servidor está scoped (config.project_ref) se usa ese.
    Si no, el usuario debe proveerlo.
    """
    if provided:
        return provided
    if app.config.project_ref:
        return app.config.project_ref
    raise ValueError(
        f"Tool '{tool_name}' requiere project_ref (o arrancar el servidor con project_ref fijo)."
    )


def looks_mutating_sql(sql: str) -> bool:
    """
    Heurística simple para evitar writes cuando read_only=True.
    La protección real debería ser:
      1) usuario DB read-only
      2) denylist/parseo
    """
    lowered = sql.strip().lower()
    # Ignorar comentarios iniciales muy básicos
    while lowered.startswith("--") or lowered.startswith("/*"):
        # Recorta hasta fin de línea o fin de bloque
        if lowered.startswith("--"):
            nl = lowered.find("\n")
            lowered = "" if nl == -1 else lowered[nl + 1 :].lstrip()
        else:
            end = lowered.find("*/")
            lowered = "" if end == -1 else lowered[end + 2 :].lstrip()

    dangerous = (
        "insert",
        "update",
        "delete",
        "alter",
        "drop",
        "create",
        "truncate",
        "grant",
        "revoke",
        "copy",
        "call",
        "do",
        "refresh",
        "vacuum",
        "reindex",
    )
    return any(lowered.startswith(k) for k in dangerous)


async def require_cost_confirmation(
    app: AppContextLike, *, cost_id: Optional[str], action: str
) -> None:
    """
    Supabase MCP tiene get_cost/confirm_cost como salvaguarda de gasto.
    Si el servidor no tiene cost confirmer, no se puede aplicar esta defensa.
    """
    if app.cost is None:
        # No forzamos si no está implementado, pero dejamos un mensaje claro.
        return
    if not cost_id:
        raise PermissionError(
            f"Acción '{action}' requiere confirmación previa de coste. "
            f"Usa get_cost y luego confirm_cost para obtener un cost_id confirmado."
        )
    ok = await app.cost.is_confirmed(cost_id=cost_id)
    if not ok:
        raise PermissionError(
            f"cost_id '{cost_id}' no confirmado o expirado. "
            f"Vuelve a ejecutar get_cost y confirm_cost."
        )
