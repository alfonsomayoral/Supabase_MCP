from __future__ import annotations

from typing import Optional, Set

from .config import Config
from .errors import ToolDisabledError

# Feature groups soportados (según docs/README oficiales)
ALL_FEATURE_GROUPS: Set[str] = {
    "account",
    "docs",
    "database",
    "debugging",
    "development",
    "functions",
    "storage",
    "branching",
}

# Por defecto: todos excepto storage
DEFAULT_FEATURE_GROUPS: Set[str] = {
    "account",
    "docs",
    "database",
    "debugging",
    "development",
    "functions",
    "branching",
}

# Tools por grupo (nombres exactos)
TOOLS_BY_GROUP: dict[str, Set[str]] = {
    "account": {
        "list_projects",
        "get_project",
        "create_project",
        "pause_project",
        "restore_project",
        "list_organizations",
        "get_organization",
        "get_cost",
        "confirm_cost",
    },
    "docs": {
        "search_docs",
    },
    "database": {
        "list_tables",
        "list_extensions",
        "list_migrations",
        "apply_migration",
        "execute_sql",
    },
    "debugging": {
        "get_logs",
        "get_advisors",
    },
    "development": {
        "get_project_url",
        "get_publishable_keys",
        "generate_typescript_types",
    },
    "functions": {
        "list_edge_functions",
        "get_edge_function",
        "deploy_edge_function",
    },
    "branching": {
        "create_branch",
        "list_branches",
        "delete_branch",
        "merge_branch",
        "reset_branch",
        "rebase_branch",
    },
    "storage": {
        "list_storage_buckets",
        "get_storage_config",
        "update_storage_config",
    },
}

# Mutating tools deshabilitadas en read-only (según README)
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


def resolve_feature_groups(config: Config) -> Set[str]:
    """
    Resuelve qué feature groups están activos.

    Reglas (alineadas con docs/README):
    - Si config.features es None => DEFAULT_FEATURE_GROUPS (sin storage).
    - Si config.features se especifica => solo esos grupos (filtrados por ALL_FEATURE_GROUPS).
    - Si project_ref está definido => se deshabilita el grupo 'account' (modo project-scoped).
    """
    if config.features is None:
        groups = set(DEFAULT_FEATURE_GROUPS)
    else:
        groups = {g for g in config.features if g in ALL_FEATURE_GROUPS}

    if config.project_ref:
        groups.discard("account")

    return groups


def enabled_tools(config: Config) -> Set[str]:
    """
    Conjunto total de tools habilitadas bajo el config efectivo.
    """
    groups = resolve_feature_groups(config)
    tools: Set[str] = set()
    for g in groups:
        tools |= TOOLS_BY_GROUP.get(g, set())

    if config.read_only:
        tools -= READ_ONLY_DISABLED_TOOLS

    return tools


def is_tool_enabled(tool_name: str, config: Config) -> bool:
    return tool_name in enabled_tools(config)


def ensure_tool_enabled(tool_name: str, config: Config) -> None:
    if not is_tool_enabled(tool_name, config):
        raise ToolDisabledError(
            f"Tool '{tool_name}' is disabled by current configuration.",
            details={
                "tool": tool_name,
                "read_only": config.read_only,
                "project_ref": bool(config.project_ref),
                "features": sorted(list(resolve_feature_groups(config))),
            },
        )
