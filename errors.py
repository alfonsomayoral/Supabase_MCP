from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional


class SupabaseMCPError(Exception):
    """
    Error base del servidor MCP.

    - message: mensaje seguro para exponer al cliente
    - details: (opcional) detalles adicionales (NO deben contener secretos)
    """

    def __init__(self, message: str, *, details: Optional[dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class ConfigError(SupabaseMCPError):
    """Configuración inválida o incompleta."""


class AuthError(SupabaseMCPError):
    """Error de autenticación/autorización (token, scopes, etc.)."""


class ToolDisabledError(SupabaseMCPError):
    """Tool deshabilitada por feature gates / read-only / project scope."""


class ReadOnlyViolationError(SupabaseMCPError):
    """Se intentó ejecutar una operación no permitida en modo read-only."""


class ExternalAPIError(SupabaseMCPError):
    """Error al llamar APIs externas (Supabase Management API, búsqueda docs, etc.)."""


class DatabaseError(SupabaseMCPError):
    """Error al ejecutar queries contra Postgres."""


@dataclass(frozen=True)
class PublicError:
    """
    Estructura pública (safe) para devolver en tool results si quieres estandarizar.
    No depende del SDK MCP, es solo un helper.
    """

    type: str
    message: str
    details: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {"type": self.type, "message": self.message, "details": self.details}


def to_public_error(exc: Exception) -> PublicError:
    """
    Normaliza excepciones internas a un formato público y seguro.
    """
    if isinstance(exc, SupabaseMCPError):
        return PublicError(type=exc.__class__.__name__, message=exc.message, details=exc.details)

    # Fallback genérico
    return PublicError(type=exc.__class__.__name__, message="Internal error", details={})
