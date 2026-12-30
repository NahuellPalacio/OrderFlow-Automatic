"""Modos de operación y entornos de la plataforma.

Cada entorno tiene host REST, canal privado de cuenta y prefijo de clave propios.
Nunca se sustituye un entorno por otro: si falla la conexión, se bloquea.
Fuente: docs.myfundedperpetuals.com (authentication, sandbox, account-streaming,
errors-and-rate-limits), contrastada el 2026-12-24.
"""
from dataclasses import dataclass

LOCAL = "LOCAL"
SANDBOX = "SANDBOX"
LIVE_READ_ONLY = "LIVE_READ_ONLY"
LIVE = "LIVE"
MODOS = (LOCAL, SANDBOX, LIVE_READ_ONLY, LIVE)


@dataclass(frozen=True)
class Entorno:
    nombre: str            # nombre local: "sandbox" o "live"
    api: str               # valor de `environment` que informan GET /v1 y el hello del flujo
    host: str              # host REST exacto, sin esquema
    flujo: str             # canal privado de cuenta
    prefijo: str           # prefijo obligatorio de la clave
    get_por_minuto: int    # presupuesto documentado de GET con clave
    get_por_hora: int


ENTORNO_SANDBOX = Entorno(
    "sandbox", "test", "sandbox.myfundedperpetuals.com",
    "wss://account-stream.myfundedperpetuals.com/v1/sandbox/stream", "fp_test_", 30, 60)
ENTORNO_LIVE = Entorno(
    "live", "live", "developers.myfundedperpetuals.com",
    "wss://account-stream.myfundedperpetuals.com/v1/stream", "fp_live_", 60, 120)

# Canal compartido de precios. No es el canal privado de la cuenta y no informa
# órdenes, fills ni saldo. Lo usa el piloto de v0.3 para las velas de marca.
CANAL_PRECIOS = "wss://api-stream.myfundedperpetuals.com/v1/market-data"

_ENTORNOS = {SANDBOX: ENTORNO_SANDBOX, LIVE_READ_ONLY: ENTORNO_LIVE, LIVE: ENTORNO_LIVE}


def entorno_de(modo):
    """Entorno de un modo externo. LOCAL no tiene entorno: no sale de la PC."""
    try:
        return _ENTORNOS[modo]
    except KeyError:
        raise ValueError(f"El modo {modo!r} no usa un entorno externo") from None


def escribe(modo):
    """Solo SANDBOX y LIVE pueden enviar órdenes. LIVE además exige estar armado."""
    return modo in (SANDBOX, LIVE)
