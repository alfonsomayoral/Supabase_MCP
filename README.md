# Supabase MCP (Python) — Documentación del servidor

Este repositorio contiene una implementación ligera de un servidor MCP (Model Control Plane)
para exponer herramientas relacionadas con Supabase (gestión de proyectos, DB, Storage,
Edge Functions, etc.). El diseño prioriza claridad, adaptadores para clientes externos y
gating por features / modo read-only.

## Visión general

- El punto de entrada CLI es `main.py` (arranca el MCP en distintos transportes).
- `server.py` construye la instancia `FastMCP`, registra herramientas y provee el
  `lifespan` con el contexto de la aplicación (clientes, adaptadores, configuración).
- Los tools están organizados en `tools/` (por grupos: `account`, `database`, `docs`, ...).
- Los clientes HTTP/DB están en `clients/` (implementan `AsyncHttpClient`, `PostgresClient`,
  `DocsSearchClient`, `StorageServiceClient`, `SupabaseManagementClient`, `CostConfirmationStore`).

## Componentes clave

- `server.py`
  - Crea `FastMCP` (con manejo compatible frente a diferencias de versión).
  - Proporciona el `lifespan` que instancia clientes y adaptadores y protege el cierre.
  - Registra tools según los feature groups resueltos por la configuración.
  - Añade un wrapper para que cada invocación pueda aplicar overrides por-request
    (query params) sin mutar la config global.

- `config.py`
  - Define `Config`, `ConfigOverrides` y `ConfigView`.
  - `load_config()` lee variables de entorno y aplica overrides de CLI.
  - `ConfigView` usa `ContextVar` para aplicar overrides por-request.

- `feature_gates.py`
  - Resuelve qué feature groups están habilitados y qué tools quedan activas.
  - Aplica reglas para modo `read_only` y `project-scoped`.

- `tools/` (varios módulos)
  - Cada módulo exporta `register(mcp)` que declara herramientas con `@mcp.tool()`.
  - Las funciones usan helpers desde `tools/__init__.py` para validar permisos,
    extraer el contexto de aplicación y resolver `project_ref`.

- `clients/`
  - `http_client.py`: wrapper `AsyncHttpClient` usando `httpx` con retries y JSON helpers.
  - `postgres.py`: `PostgresClient` basado en `asyncpg` con pools (read-write y opcional read-only).
  - `supabase_management.py`: cliente para API de gestión (deploy, branches, projects, logs).
  - `docs_search.py`: cliente para búsqueda en docs (opcional: endpoint propio o fallback GitHub).
  - `storage_service.py`: llamadas al Storage API del proyecto.
  - `cost_confirmation.py`: store en memoria para flujo get_cost/confirm_cost.

## Flujo de ejecución y Lifespan

1. `create_mcp()` en `server.py` llama a `load_config()` y construye `ConfigView`.
2. Se construyen los clientes (`SupabaseManagementClient`, `PostgresClient`, `DocsSearchClient`, `CostConfirmationStore`).
3. Se envuelven en adaptadores (`_ManagementAdapter`, `_PostgresAdapter`, `_CostConfirmerAdapter`) para exponer las
   interfaces que esperan los tools.
4. El contexto (`SupabaseAppContext`) se yield en el `lifespan` y las herramientas acceden a él mediante `get_app(ctx)`.

## Registro y gating de tools

- `_register_tools()` en `server.py` importa dinámicamente módulos de `tools/` según
  los feature groups resueltos.
- Además de no registrar módulos de grupos deshabilitados, cada tool ejecuta
  comprobaciones en runtime (p. ej. `assert_tool_enabled`, `assert_not_read_only`).

## Seguridad y protecciones

- Read-only: hay múltiples capas de defensa:
  - `feature_gates` remueve tools mutantes cuando `read_only=True`.
  - `tools` llaman `assert_not_read_only()` donde aplica.
  - `PostgresClient` y utilidades en `security.py` detectan SQL mutante (heurísticas/regex).
  - Se recomienda usar un DSN Postgres con credenciales realmente read-only.

- Secret redaction: `security.py` incluye helpers para redaccion de secretos en objetos.

- Cost confirmation: flujo opcional para operaciones que implican coste (`create_project`, `create_branch`, ...)
  mediante tokens emitidos por `CostConfirmationStore`.

## Configuración

Las opciones principales se leen desde variables de entorno y pueden sobrescribirse
por CLI o por query params (por-request):

- Variables relevantes (ejemplos):
  - `SUPABASE_API_BASE_URL` (default: https://api.supabase.com)
  - `SUPABASE_ACCESS_TOKEN` (PAT para Management API)
  - `SUPABASE_PROJECT_REF` (scoped mode)
  - `SUPABASE_DB_DSN_READWRITE`, `SUPABASE_DB_DSN_READONLY`
  - `SUPABASE_MCP_FEATURES` (CSV)
  - `SUPABASE_MCP_READ_ONLY` (true/false)

Overrides por request: `ConfigView` lee query params como `read_only`, `project_ref`, `features`
cuando el servidor se ejecuta vía ASGI/HTTP y aplica esos valores únicamente para la petición.

## Instalación y ejecución

1. Instalar dependencias:

```bash
pip install -r supabase_mcp/requirements.txt
```

2. Ejecutar en modo stdio (local):

```bash
python -m supabase_mcp.main --transport stdio
```

3. Ejecutar como ASGI (HTTP) con `uvicorn`:

```bash
python -m supabase_mcp.main --transport streamable-http --host 0.0.0.0 --port 8000
# o directamente con uvicorn:
uvicorn supabase_mcp.server:create_asgi_app --host 0.0.0.0 --port 8000
```

Nota: `create_asgi_app()` depende de `starlette` y `uvicorn` si quieres usar ASGI.

## Testing

Se usa `pytest` y `pytest-asyncio`. Ejecutar:

```bash
pytest -q
```

Los tests usan mocks para los clientes (`unittest.mock`) y son una buena guía para
entender las expectativas de las interfaces de los clientes.

## Desarrollo y extensibilidad

- Añadir un nuevo grupo de tools: crear módulo en `tools/` con `register(mcp)`.
- Proveer un cliente real para `clients/` o adaptar el existente; los adapters en
  `server.py` normalizan firmas para los tools.
- Para producción, reemplazar `CostConfirmationStore` en memoria por Redis u otro
  store compartido si hay múltiples réplicas.

## Notas finales y recomendaciones

- Esta implementación está pensada para ser un punto de partida self-hosted.
- No confíes únicamente en las heurísticas de detección de SQL mutante — utiliza
  credenciales DB con permisos apropiados y revisa las rutas que exponen cambios.
- Revisa `requirements.txt` y fija versiones exactas tras pruebas de integración.

Archivo de referencia: [supabase_mcp/requirements.txt](requirements.txt)

Si quieres, puedo: fijar versiones exactas en `requirements.txt`, añadir ejemplos
de `docker-compose` con Postgres, o generar un conjunto de ejemplos de requests
para probar las tools HTTP.
