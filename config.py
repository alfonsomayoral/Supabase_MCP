from __future__ import annotations

import os
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Set, Tuple


def _parse_bool(value: Optional[str], default: bool = False) -> bool:
    if value is None:
        return default
    v = value.strip().lower()
    if v in {"1", "true", "t", "yes", "y", "on"}:
        return True
    if v in {"0", "false", "f", "no", "n", "off"}:
        return False
    return default


def _parse_csv_set(value: Optional[str]) -> Optional[Set[str]]:
    if value is None:
        return None
    items = [x.strip() for x in value.split(",")]
    items = [x for x in items if x]
    return set(items) if items else None


def _env(*names: str, default: Optional[str] = None) -> Optional[str]:
    for n in names:
        v = os.getenv(n)
        if v is not None and v != "":
            return v
    return default


@dataclass(frozen=True)
class Config:
    """
    Config base del servidor.

    IMPORTANTE:
    - read_only / project_ref / features se pueden sobreescribir por query params.
    """

    # Supabase control-plane (Management API)
    supabase_api_base_url: str
    supabase_access_token: Optional[str]

    # Proyecto por defecto (puede venir por env/CLI)
    project_ref: Optional[str]

    # Feature gating
    read_only: bool
    features: Optional[Set[str]]

    # Postgres
    db_dsn_readwrite: Optional[str]
    db_dsn_readonly: Optional[str]

    # Docs search
    docs_base_url: str

    # Runtime
    request_timeout_seconds: float
    cost_confirmation_ttl_seconds: int

    # HTTP transport options (para streamable-http / sse)
    host: str
    port: int
    mount_path: str
    stateless_http: bool
    json_response: bool


@dataclass(frozen=True)
class ConfigOverrides:
    """
    Overrides por request (query params) o por CLI.

    Solo sobreescribimos lo que Supabase expone como query params:
    - read_only
    - project_ref
    - features
    """

    read_only: Optional[bool] = None
    project_ref: Optional[str] = None
    features: Optional[Set[str]] = None

    def is_empty(self) -> bool:
        return self.read_only is None and self.project_ref is None and self.features is None


# ContextVar para aplicar overrides por-request sin mutar el Config base.
_request_overrides_var: ContextVar[Optional[ConfigOverrides]] = ContextVar(
    "supabase_mcp_request_overrides",
    default=None,
)


class ConfigView:
    """
    Vista de config que resuelve overrides por-request desde un ContextVar.

    Los tools típicamente hacen: app = get_app(ctx); app.config.read_only ...
    Con ConfigView, eso puede reflejar query params actuales sin mutar globals.
    """

    def __init__(self, base: Config) -> None:
        self._base = base

    @property
    def base(self) -> Config:
        return self._base

    def _ovr(self) -> Optional[ConfigOverrides]:
        return _request_overrides_var.get()

    def set_overrides(self, overrides: Optional[ConfigOverrides]) -> Any:
        """
        Devuelve un token (de ContextVar) para poder resetear.
        """
        return _request_overrides_var.set(overrides)

    def reset_overrides(self, token: Any) -> None:
        _request_overrides_var.reset(token)

    def effective(self) -> Config:
        """
        Devuelve un Config materializado con overrides aplicados.
        Útil para cálculos puntuales (p.ej. tool gating).
        """
        ov = self._ovr()
        if ov is None or ov.is_empty():
            return self._base

        return Config(
            supabase_api_base_url=self._base.supabase_api_base_url,
            supabase_access_token=self._base.supabase_access_token,
            project_ref=ov.project_ref if ov.project_ref is not None else self._base.project_ref,
            read_only=ov.read_only if ov.read_only is not None else self._base.read_only,
            features=ov.features if ov.features is not None else self._base.features,
            db_dsn_readwrite=self._base.db_dsn_readwrite,
            db_dsn_readonly=self._base.db_dsn_readonly,
            docs_base_url=self._base.docs_base_url,
            request_timeout_seconds=self._base.request_timeout_seconds,
            cost_confirmation_ttl_seconds=self._base.cost_confirmation_ttl_seconds,
            host=self._base.host,
            port=self._base.port,
            mount_path=self._base.mount_path,
            stateless_http=self._base.stateless_http,
            json_response=self._base.json_response,
        )

    # --- Campos con overrides ---

    @property
    def read_only(self) -> bool:
        ov = self._ovr()
        if ov is not None and ov.read_only is not None:
            return ov.read_only
        return self._base.read_only

    @property
    def project_ref(self) -> Optional[str]:
        ov = self._ovr()
        if ov is not None and ov.project_ref is not None:
            return ov.project_ref
        return self._base.project_ref

    @property
    def features(self) -> Optional[Set[str]]:
        ov = self._ovr()
        if ov is not None and ov.features is not None:
            return ov.features
        return self._base.features

    # --- Campos no-overridable (si necesitas, amplía) ---

    @property
    def supabase_api_base_url(self) -> str:
        return self._base.supabase_api_base_url

    @property
    def supabase_access_token(self) -> Optional[str]:
        return self._base.supabase_access_token

    @property
    def db_dsn_readwrite(self) -> Optional[str]:
        return self._base.db_dsn_readwrite

    @property
    def db_dsn_readonly(self) -> Optional[str]:
        return self._base.db_dsn_readonly

    @property
    def docs_base_url(self) -> str:
        return self._base.docs_base_url

    @property
    def request_timeout_seconds(self) -> float:
        return self._base.request_timeout_seconds

    @property
    def cost_confirmation_ttl_seconds(self) -> int:
        return self._base.cost_confirmation_ttl_seconds

    @property
    def host(self) -> str:
        return self._base.host

    @property
    def port(self) -> int:
        return self._base.port

    @property
    def mount_path(self) -> str:
        return self._base.mount_path

    @property
    def stateless_http(self) -> bool:
        return self._base.stateless_http

    @property
    def json_response(self) -> bool:
        return self._base.json_response


def parse_query_overrides(query_params: Mapping[str, Any]) -> ConfigOverrides:
    """
    Parsea query params estilo:
      ?read_only=true&project_ref=abc&features=database,docs
    """
    read_only_raw = query_params.get("read_only")
    project_ref_raw = query_params.get("project_ref")
    features_raw = query_params.get("features")

    read_only = None
    if read_only_raw is not None:
        read_only = _parse_bool(str(read_only_raw), default=False)

    project_ref = None
    if project_ref_raw is not None and str(project_ref_raw).strip() != "":
        project_ref = str(project_ref_raw).strip()

    features = None
    if features_raw is not None:
        features = _parse_csv_set(str(features_raw))

    return ConfigOverrides(read_only=read_only, project_ref=project_ref, features=features)


def set_request_overrides_from_ctx(ctx: Any) -> Tuple[Optional[Any], Optional[ConfigOverrides]]:
    """
    Intenta extraer query_params desde ctx.request_context.request.query_params.
    Si no hay request (stdio), no hace nada.

    Devuelve: (token, overrides) para poder resetear.
    """
    try:
        rc = getattr(ctx, "request_context", None)
        req = getattr(rc, "request", None) if rc is not None else None
        qp = getattr(req, "query_params", None) if req is not None else None
        if qp is None:
            return None, None

        # Starlette QueryParams es Mapping[str, str]
        params: dict[str, Any] = dict(qp)
        overrides = parse_query_overrides(params)
        if overrides.is_empty():
            return None, None

        token = _request_overrides_var.set(overrides)
        return token, overrides
    except Exception:
        # Nunca romper tools por un fallo aquí
        return None, None


def reset_request_overrides(token: Any) -> None:
    if token is None:
        return
    _request_overrides_var.reset(token)


def load_config(*, overrides: Optional[ConfigOverrides] = None) -> Config:
    """
    Carga configuración base desde ENV y aplica overrides (normalmente CLI).
    (Los overrides por query params se aplican por-request via ContextVar.)
    """

    base = Config(
        supabase_api_base_url=_env("SUPABASE_API_BASE_URL", default="https://api.supabase.com") or "https://api.supabase.com",
        supabase_access_token=_env("SUPABASE_ACCESS_TOKEN"),
        project_ref=_env("SUPABASE_PROJECT_REF", "SUPABASE_MCP_PROJECT_REF"),
        read_only=_parse_bool(_env("SUPABASE_MCP_READ_ONLY", default="false"), default=False),
        features=_parse_csv_set(_env("SUPABASE_MCP_FEATURES")),
        db_dsn_readwrite=_env("SUPABASE_DB_DSN_READWRITE", "SUPABASE_DB_DSN"),
        db_dsn_readonly=_env("SUPABASE_DB_DSN_READONLY"),
        docs_base_url=_env("SUPABASE_DOCS_BASE_URL", default="https://supabase.com") or "https://supabase.com",
        request_timeout_seconds=float(_env("SUPABASE_MCP_REQUEST_TIMEOUT_SECONDS", default="30") or "30"),
        cost_confirmation_ttl_seconds=int(_env("SUPABASE_MCP_COST_CONFIRM_TTL_SECONDS", default="1800") or "1800"),
        host=_env("SUPABASE_MCP_HOST", default="127.0.0.1") or "127.0.0.1",
        port=int(_env("SUPABASE_MCP_PORT", default="8000") or "8000"),
        mount_path=_env("SUPABASE_MCP_MOUNT_PATH", default="/mcp") or "/mcp",
        stateless_http=_parse_bool(_env("SUPABASE_MCP_STATELESS_HTTP", default="false"), default=False),
        json_response=_parse_bool(_env("SUPABASE_MCP_JSON_RESPONSE", default="false"), default=False),
    )

    if overrides is None or overrides.is_empty():
        return base

    # Aplica overrides estilo CLI (NO query params)
    return Config(
        supabase_api_base_url=base.supabase_api_base_url,
        supabase_access_token=base.supabase_access_token,
        project_ref=overrides.project_ref if overrides.project_ref is not None else base.project_ref,
        read_only=overrides.read_only if overrides.read_only is not None else base.read_only,
        features=overrides.features if overrides.features is not None else base.features,
        db_dsn_readwrite=base.db_dsn_readwrite,
        db_dsn_readonly=base.db_dsn_readonly,
        docs_base_url=base.docs_base_url,
        request_timeout_seconds=base.request_timeout_seconds,
        cost_confirmation_ttl_seconds=base.cost_confirmation_ttl_seconds,
        host=base.host,
        port=base.port,
        mount_path=base.mount_path,
        stateless_http=base.stateless_http,
        json_response=base.json_response,
    )
