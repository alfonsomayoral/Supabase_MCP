# supabase_mcp/server.py
from __future__ import annotations

import contextlib
import functools
import importlib
import inspect
from dataclasses import dataclass
from typing import Any, AsyncIterator, Dict, Mapping, Optional, Sequence, Set, Tuple

from mcp.server.fastmcp import FastMCP

from .config import (
    Config,
    ConfigOverrides,
    ConfigView,
    load_config,
    reset_request_overrides,
    set_request_overrides_from_ctx,
)
from .feature_gates import enabled_tools, resolve_feature_groups

# Clients (según los archivos adjuntos)
try:
    from clients import (
        CostConfirmationStore,
        DocsSearchClient,
        PostgresClient,
        StorageServiceClient,
        SupabaseManagementClient,
    )
except Exception:  # pragma: no cover
    from clients.cost_confirmation import CostConfirmationStore
    from clients.docs_search import DocsSearchClient
    from clients.postgres import PostgresClient
    from clients.storage_service import StorageServiceClient
    from clients.supabase_management import SupabaseManagementClient


# -------------------------
# Adapters para encajar con los Protocols esperados por tools/__init__.py
# -------------------------


class _CostConfirmerAdapter:
    """
    Adapter async para que tools puedan hacer:
      - create_estimate(action, payload) -> {cost_id, ...}
      - confirm(cost_id) -> bool
      - is_confirmed(cost_id) -> bool
    """

    def __init__(self, store: CostConfirmationStore) -> None:
        self._store = store

    async def create_estimate(self, *, action: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        # En Supabase oficial, esto sería una estimación real; aquí emitimos un token firmado.
        token = self._store.issue({"action": action, "payload": payload})
        return {
            "action": action,
            "payload": payload,
            "cost_id": token,
            "ttl_seconds": int(getattr(self._store, "ttl_seconds", 1800)),
            "note": (
                "This is a lightweight self-hosted cost confirmation token. "
                "Call confirm_cost(cost_id) to confirm."
            ),
        }

    async def confirm(self, *, cost_id: str) -> bool:
        return bool(self._store.confirm(cost_id))

    async def is_confirmed(self, *, cost_id: str) -> bool:
        return bool(self._store.is_confirmed(cost_id))


class _PostgresAdapter:
    """
    Ajusta firmas y shape de list_tables para que funcione con:
      - tools/database.py
      - tools/development.py (fallback generate_typescript_types)
    """

    def __init__(self, client: PostgresClient) -> None:
        self._pg = client

    async def list_extensions(self) -> Any:
        return await self._pg.list_extensions(read_only=True)

    async def list_migrations(self) -> Any:
        return await self._pg.list_migrations(read_only=True)

    async def execute_sql(self, *, sql: str, read_only: bool) -> Any:
        # El client ya tiene protección de mutaciones si read_only=True
        return await self._pg.execute_sql(sql, read_only=bool(read_only), enforce_read_only=True)

    async def apply_migration(self, *, name: str, sql: str) -> Any:
        # El client usa `query=...`
        return await self._pg.apply_migration(name=name, query=sql, read_only=False)

    async def list_tables(self, *, schemas: Sequence[str]) -> Any:
        """
        Devuelve una estructura agrupada por schema, compatible con el fallback de
        generate_typescript_types en tools/development.py:
          [
            {
              "schema": "public",
              "tables": [
                {"name": "todos", "columns": [{"name": "...", "type": "...", "nullable": bool}, ...]}
              ]
            },
            ...
          ]
        """
        rows = await self._pg.list_tables(schemas=list(schemas), include_views=False, read_only=True)

        by_schema: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            schema = r.get("table_schema") or r.get("schema") or "public"
            table_name = r.get("table_name") or r.get("name")
            cols = r.get("columns") or []
            if not table_name:
                continue

            schema_obj = by_schema.setdefault(schema, {"schema": schema, "tables": []})
            table_obj: Dict[str, Any] = {"name": table_name, "columns": []}

            if isinstance(cols, list):
                for c in cols:
                    if not isinstance(c, dict):
                        continue
                    col_name = c.get("column_name") or c.get("name")
                    col_type = c.get("data_type") or c.get("udt_name") or c.get("type") or "any"
                    is_nullable = c.get("is_nullable")
                    nullable = bool(is_nullable == "YES" or c.get("nullable") is True)
                    if col_name:
                        table_obj["columns"].append(
                            {"name": str(col_name), "type": str(col_type), "nullable": nullable}
                        )

            schema_obj["tables"].append(table_obj)

        # Sort estable
        out = list(by_schema.values())
        out.sort(key=lambda x: str(x.get("schema", "")))
        for s in out:
            s["tables"].sort(key=lambda t: str(t.get("name", "")))
        return out


class _ManagementAdapter:
    """
    Ajusta SupabaseManagementClient a la interfaz esperada por tools/*.
    """

    def __init__(self, client: SupabaseManagementClient) -> None:
        self._mgmt = client

    # ---------- Account ----------
    async def list_projects(self) -> Any:
        return await self._mgmt.list_projects()

    async def get_project(self, *, project_ref: str) -> Any:
        return await self._mgmt.get_project(project_ref)

    async def create_project(self, *, payload: Dict[str, Any]) -> Any:
        # Esperamos al menos: name, organization_slug, db_pass
        name = payload.get("name")
        org = payload.get("organization_slug") or payload.get("org_slug") or payload.get("organization")
        db_pass = payload.get("db_pass") or payload.get("db_password") or payload.get("password")

        if not isinstance(name, str) or not name.strip():
            raise ValueError("create_project: payload.name es requerido")
        if not isinstance(org, str) or not org.strip():
            raise ValueError("create_project: payload.organization_slug es requerido")
        if not isinstance(db_pass, str) or not db_pass:
            raise ValueError("create_project: payload.db_pass es requerido")

        # Campos opcionales conocidos
        region = payload.get("region")
        region_selection = payload.get("region_selection")
        desired_instance_size = payload.get("desired_instance_size")
        kps_enabled = payload.get("kps_enabled")
        template_url = payload.get("template_url")

        known = {
            "name",
            "organization_slug",
            "org_slug",
            "organization",
            "db_pass",
            "db_password",
            "password",
            "region",
            "region_selection",
            "desired_instance_size",
            "kps_enabled",
            "template_url",
        }
        extra = {k: v for k, v in payload.items() if k not in known}

        return await self._mgmt.create_project(
            name=name,
            organization_slug=org,
            db_pass=db_pass,
            region=region if isinstance(region, str) else None,
            region_selection=region_selection if isinstance(region_selection, dict) else None,
            desired_instance_size=desired_instance_size if isinstance(desired_instance_size, str) else None,
            kps_enabled=bool(kps_enabled) if kps_enabled is not None else None,
            template_url=template_url if isinstance(template_url, str) else None,
            extra=extra or None,
        )

    async def pause_project(self, *, project_ref: str) -> Any:
        return await self._mgmt.pause_project(project_ref)

    async def restore_project(self, *, project_ref: str) -> Any:
        return await self._mgmt.restore_project(project_ref)

    async def list_organizations(self) -> Any:
        return await self._mgmt.list_organizations()

    async def get_organization(self, *, organization_id: str) -> Any:
        # En el client el método se llama get_organization(slug)
        return await self._mgmt.get_organization(organization_id)

    # ---------- Debugging ----------
    async def get_logs(self, *, project_ref: str, payload: Dict[str, Any]) -> Any:
        limit = int(payload.get("limit", 200))
        limit = max(1, min(limit, 1000))

        service = payload.get("service")
        start_time = payload.get("start_time")
        end_time = payload.get("end_time")

        # Best-effort: el endpoint analytics acepta "sql" + iso_timestamp_start/end.
        # Filtrado por service lo hacemos en SQL si está disponible.
        where = []
        if isinstance(service, str) and service.strip():
            # escape simple de comillas
            svc = service.replace("'", "''")
            where.append(f"service = '{svc}'")

        sql = "select * from logs.all"
        if where:
            sql += " where " + " and ".join(where)
        sql += f" limit {limit}"

        return await self._mgmt.query_logs(
            project_ref,
            sql=sql,
            iso_timestamp_start=start_time if isinstance(start_time, str) else None,
            iso_timestamp_end=end_time if isinstance(end_time, str) else None,
        )

    async def get_advisors(self, *, project_ref: str) -> Any:
        return await self._mgmt.get_advisors(project_ref)

    # ---------- Development ----------
    async def get_project_url(self, *, project_ref: str) -> Any:
        proj = await self._mgmt.get_project(project_ref)
        if isinstance(proj, dict):
            return self._mgmt.derive_project_url(project_ref, proj)
        return self._mgmt.derive_project_url(project_ref, None)

    async def get_publishable_keys(self, *, project_ref: str) -> Any:
        keys = await self._mgmt.get_api_keys(project_ref, reveal=False)
        out = []
        for k in keys or []:
            if not isinstance(k, dict):
                continue
            t = str(k.get("type") or "").lower()
            n = str(k.get("name") or "").lower()
            if t in {"anon", "publishable"} or "anon" in n or "publishable" in n:
                out.append(k)
        return out

    async def generate_typescript_types(self, *, project_ref: str, payload: Dict[str, Any]) -> Any:
        # No hay endpoint público estable aquí. tools/development.py hace fallback.
        raise NotImplementedError("generate_typescript_types: not available via Management API in this build")

    # ---------- Functions ----------
    async def list_edge_functions(self, *, project_ref: str) -> Any:
        return await self._mgmt.list_edge_functions(project_ref)

    async def get_edge_function(self, *, project_ref: str, name: str) -> Any:
        # Best-effort: si existe endpoint directo, úsalo; si no, filtra list_edge_functions.
        http = getattr(self._mgmt, "_http", None)
        if http is not None:
            try:
                data = await http.request_json("GET", f"/v1/projects/{project_ref}/functions/{name}")
                return data
            except Exception:
                pass

        items = await self._mgmt.list_edge_functions(project_ref)
        if isinstance(items, list):
            for it in items:
                if not isinstance(it, dict):
                    continue
                slug = it.get("slug") or it.get("name")
                if slug == name:
                    return it
        return {"not_found": True, "name": name}

    async def deploy_edge_function(self, *, project_ref: str, payload: Dict[str, Any]) -> Any:
        name = payload.get("name")
        files = payload.get("files")
        verify_jwt = payload.get("verify_jwt")
        import_map = payload.get("import_map")

        if not isinstance(name, str) or not name.strip():
            raise ValueError("deploy_edge_function: 'name' es requerido")
        if not isinstance(files, dict) or not files:
            raise ValueError("deploy_edge_function: 'files' debe ser un dict {path: content}")

        bfiles: Dict[str, bytes] = {}
        for path, content in files.items():
            if not isinstance(path, str) or not path.strip():
                continue
            if not isinstance(content, str):
                content = str(content)
            bfiles[path] = content.encode("utf-8")

        if isinstance(import_map, str) and import_map.strip():
            # Convención común: import_map.json en root
            bfiles["import_map.json"] = import_map.encode("utf-8")

        result = await self._mgmt.deploy_edge_function_from_files(project_ref, slug=name, files=bfiles)

        # Config opcional post-deploy
        if verify_jwt is not None:
            try:
                await self._mgmt.update_edge_function_config(
                    project_ref,
                    function_slug=name,
                    config_patch={"verify_jwt": bool(verify_jwt)},
                )
            except Exception:
                # No bloqueamos el deploy si la config patch falla
                pass

        return result

    # ---------- Branching ----------
    async def create_branch(self, *, project_ref: str, payload: Dict[str, Any]) -> Any:
        name = payload.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("create_branch: payload.name es requerido")

        extra: Dict[str, Any] = {}
        parent_branch_id = payload.get("parent_branch_id")
        if parent_branch_id is not None:
            extra["parent_branch_id"] = parent_branch_id

        return await self._mgmt.create_branch(project_ref, branch_name=name, extra=extra or None)

    async def list_branches(self, *, project_ref: str) -> Any:
        return await self._mgmt.list_branches(project_ref)

    async def delete_branch(self, *, project_ref: str, branch_id: str) -> Any:
        _ = project_ref  # API usa branch_id global
        return await self._mgmt.delete_branch(branch_id, force=True)

    async def merge_branch(self, *, project_ref: str, payload: Dict[str, Any]) -> Any:
        _ = project_ref
        source = payload.get("source_branch_id")
        target = payload.get("target_branch_id")
        if not isinstance(source, str) or not isinstance(target, str):
            raise ValueError("merge_branch: requiere source_branch_id y target_branch_id")
        return await self._mgmt.merge_branch(source, body={"target_branch_id": target})

    async def reset_branch(self, *, project_ref: str, payload: Dict[str, Any]) -> Any:
        _ = project_ref
        branch_id = payload.get("branch_id")
        if not isinstance(branch_id, str):
            raise ValueError("reset_branch: requiere branch_id")
        body = dict(payload)
        body.pop("branch_id", None)
        return await self._mgmt.reset_branch(branch_id, body=body)

    async def rebase_branch(self, *, project_ref: str, payload: Dict[str, Any]) -> Any:
        _ = project_ref
        branch_id = payload.get("branch_id")
        onto = payload.get("onto_branch_id")
        if not isinstance(branch_id, str) or not isinstance(onto, str):
            raise ValueError("rebase_branch: requiere branch_id y onto_branch_id")
        return await self._mgmt.rebase_branch(branch_id, body={"onto_branch_id": onto})

    # ---------- Storage ----------
    async def _pick_storage_key(self, project_ref: str) -> Tuple[str, str]:
        """
        Devuelve (project_url, api_key) para llamar al Storage API del proyecto.
        """
        project_url = await self.get_project_url(project_ref=project_ref)

        keys = await self._mgmt.get_api_keys(project_ref, reveal=True)
        candidates: list[tuple[int, dict]] = []
        for k in keys or []:
            if not isinstance(k, dict):
                continue
            t = str(k.get("type") or "").lower()
            n = str(k.get("name") or "").lower()

            # Preferimos secret/service_role
            score = 0
            if t in {"service_role", "secret"}:
                score += 10
            if "service" in n or "secret" in n:
                score += 5

            candidates.append((score, k))

        candidates.sort(key=lambda x: x[0], reverse=True)

        for _, k in candidates:
            val = (
                k.get("api_key")
                or k.get("key")
                or k.get("value")
                or k.get("secret")
                or k.get("jwt")
            )
            if isinstance(val, str) and val.strip():
                return str(project_url), val

        raise RuntimeError(
            "No se pudo obtener una API key secreta/service_role para Storage. "
            "Asegúrate de que el PAT tenga permisos y que /api-keys?reveal=true devuelva claves con valor."
        )

    async def list_storage_buckets(self, *, project_ref: str) -> Any:
        project_url, api_key = await self._pick_storage_key(project_ref)
        client = StorageServiceClient(project_url=project_url, api_key=api_key)
        try:
            return await client.list_buckets()
        finally:
            with contextlib.suppress(Exception):
                await client.aclose()

    async def get_storage_config(self, *, project_ref: str) -> Any:
        return await self._mgmt.get_storage_config(project_ref)

    async def update_storage_config(self, *, project_ref: str, payload: Dict[str, Any]) -> Any:
        return await self._mgmt.update_storage_config(project_ref, patch=payload)


# -------------------------
# App Context (lo que tools.get_app(ctx) espera)
# -------------------------


@dataclass
class SupabaseAppContext:
    """
    Objeto guardado en ctx.request_context.lifespan_context.
    Los tools lo consumen via get_app(ctx) (en tools/__init__.py).
    """

    config: ConfigView
    mgmt: Any
    pg: Any
    docs: Any
    cost: Optional[Any]

    # Útil para debugging/gating extra si lo necesitas
    base_enabled_tools: Set[str]


# -------------------------
# Infra de servidor
# -------------------------


def _patch_tool_decorator_for_request_overrides(mcp: FastMCP) -> None:
    """
    Envuelve mcp.tool() para:
      - setear overrides desde query params (si estamos en HTTP)
      - resetear al terminar

    Permite que app.config.* refleje query params por-request sin tocar tools.
    """
    original_tool = mcp.tool

    def tool_wrapper(*t_args: Any, **t_kwargs: Any):
        decorator = original_tool(*t_args, **t_kwargs)

        def _decorate(fn):
            async_fn = fn
            if not inspect.iscoroutinefunction(fn):

                async def async_fn(*a, **kw):  # type: ignore[misc]
                    return fn(*a, **kw)

            @functools.wraps(fn)
            async def wrapped(*args, **kwargs):
                # Busca un objeto Context en args/kwargs (según FastMCP injection)
                ctx = None
                for v in list(kwargs.values()) + list(args):
                    if hasattr(v, "request_context"):
                        ctx = v
                        break

                token = None
                if ctx is not None:
                    token, _ = set_request_overrides_from_ctx(ctx)

                try:
                    return await async_fn(*args, **kwargs)
                finally:
                    if token is not None:
                        reset_request_overrides(token)

            return decorator(wrapped)

        return _decorate

    # Monkey patch acotado al servidor
    mcp.tool = tool_wrapper  # type: ignore[assignment]


def _safe_fastmcp_init(**kwargs: Any) -> FastMCP:
    """
    Inicializa FastMCP tolerando diferencias de versión (kwargs no soportados).
    """
    try:
        return FastMCP(**kwargs)
    except TypeError:
        # Intenta sin parámetros opcionales que pueden variar por versión
        for k in [
            "host",
            "port",
            "sse_path",
            "message_path",
            "mount_path",
            "json_response",
            "stateless_http",
        ]:
            kwargs.pop(k, None)
        return FastMCP(**kwargs)


def _import_tool_module(candidates: Sequence[str]):
    last_err: Optional[BaseException] = None
    for modname in candidates:
        try:
            return importlib.import_module(modname)
        except BaseException as e:  # pragma: no cover
            last_err = e
    if last_err is not None:
        # No reventamos el servidor por un tool module faltante.
        return None
    return None


def _register_tools(mcp: FastMCP, *, base_config: Config) -> None:
    """
    Registra tools según feature groups del config base.

    Nota: aunque tools también hacen gating en runtime via app.config.features,
    es mejor no registrar módulos completos si el grupo está deshabilitado.
    """
    groups = resolve_feature_groups(base_config)

    # Precalcula tools habilitadas en config base (sin overrides por request)
    enabled = enabled_tools(base_config)

    def call_register(mod) -> None:
        reg = getattr(mod, "register", None)
        if not callable(reg):
            return
        try:
            reg(mcp, enabled_tools=enabled)  # compat si tuvieras esa firma
        except TypeError:
            reg(mcp)

    # Mapeo de grupos -> módulos (con fallbacks por typos habituales)
    group_modules: Dict[str, Sequence[str]] = {
        "docs": ("tools.docs",),
        "database": ("tools.database",),
        "debugging": ("tools.debugging", "tools.debbuging"),
        "development": ("tools.development",),
        "functions": ("tools.functions",),
        "branching": ("tools.branching",),
        "storage": ("tools.storage",),
        # account: depende de que exista un módulo real con register().
        "account": ("tools.account", "tools.account_tools"),
    }

    for g in groups:
        mods = group_modules.get(g)
        if not mods:
            continue
        mod = _import_tool_module(mods)
        if mod is None:
            continue
        call_register(mod)


def create_mcp(*, overrides: Optional[ConfigOverrides] = None) -> FastMCP:
    """
    Crea la instancia FastMCP y registra tools.
    """
    base_config = load_config(overrides=overrides)
    config_view = ConfigView(base_config)

    @contextlib.asynccontextmanager
    async def lifespan(server: FastMCP) -> AsyncIterator[SupabaseAppContext]:
        _ = server  # FastMCP lo pasa, no siempre se usa

        # Instancia clients base
        mgmt_client = SupabaseManagementClient(
            access_token=base_config.supabase_access_token,
            base_url=getattr(base_config, "supabase_api_base_url", "https://api.supabase.com"),
            timeout_s=float(getattr(base_config, "request_timeout_seconds", 30.0)),
        )
        pg_client = PostgresClient(
            dsn_readwrite=base_config.db_dsn_readwrite,
            dsn_readonly=getattr(base_config, "db_dsn_readonly", None),
        )
        docs_client = DocsSearchClient(
            docs_search_api_url=getattr(base_config, "docs_search_api_url", None)
            or getattr(base_config, "docs_base_url", None),
            github_token=getattr(base_config, "github_token", None),
        )

        # Cost confirmation (opcional pero recomendado)
        secret = getattr(base_config, "cost_confirmation_secret", None) or base_config.supabase_access_token
        ttl = int(getattr(base_config, "cost_confirmation_ttl_seconds", 30 * 60))
        cost_store = CostConfirmationStore(secret=str(secret), ttl_seconds=ttl)
        cost_adapter = _CostConfirmerAdapter(cost_store)

        # Adapters para tools/*
        mgmt = _ManagementAdapter(mgmt_client)
        pg = _PostgresAdapter(pg_client)

        ctx = SupabaseAppContext(
            config=config_view,
            mgmt=mgmt,
            pg=pg,
            docs=docs_client,
            cost=cost_adapter,
            base_enabled_tools=enabled_tools(base_config),
        )

        try:
            yield ctx
        finally:
            # Cierre ordenado
            with contextlib.suppress(Exception):
                await docs_client.aclose()
            with contextlib.suppress(Exception):
                await pg_client.aclose()
            with contextlib.suppress(Exception):
                await mgmt_client.aclose()

    # Construye kwargs de FastMCP tolerando configs parciales
    mcp_kwargs: Dict[str, Any] = {"name": "supabase", "lifespan": lifespan}
    for k in ("stateless_http", "json_response", "host", "port"):
        if hasattr(base_config, k):
            mcp_kwargs[k] = getattr(base_config, k)

    mcp = _safe_fastmcp_init(**mcp_kwargs)

    # Ajusta mount_path si existe
    try:
        if getattr(mcp, "settings", None) is not None and hasattr(base_config, "mount_path"):
            setattr(mcp.settings, "mount_path", base_config.mount_path)
    except Exception:
        pass

    # Overrides por-request (query params)
    _patch_tool_decorator_for_request_overrides(mcp)

    # Registra tools por feature groups
    _register_tools(mcp, base_config=base_config)

    return mcp


def create_asgi_app(*, overrides: Optional[ConfigOverrides] = None):
    """
    Devuelve un ASGI app (Starlette) con el MCP montado en mount_path,
    ideal para uvicorn/gunicorn.
    """
    mcp = create_mcp(overrides=overrides)

    try:
        from starlette.applications import Starlette
        from starlette.routing import Mount
    except Exception as e:  # pragma: no cover
        raise RuntimeError("Starlette is required for create_asgi_app(). Install starlette.") from e

    @contextlib.asynccontextmanager
    async def lifespan(app):
        async with contextlib.AsyncExitStack() as stack:
            await stack.enter_async_context(mcp.session_manager.run())
            yield

    mount_path = "/mcp"
    try:
        if getattr(mcp, "settings", None) is not None:
            mount_path = getattr(mcp.settings, "mount_path", mount_path) or mount_path
    except Exception:
        pass

    app = Starlette(
        lifespan=lifespan,
        routes=[
            Mount(mount_path, app=mcp.streamable_http_app()),
        ],
    )
    return app
