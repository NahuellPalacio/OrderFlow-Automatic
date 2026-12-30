"""Errores de ejecución. Ningún mensaje incluye claves ni cabeceras."""


class ErrorEjecucion(Exception):
    """Base de los errores del paquete."""


class ConfiguracionInvalida(ErrorEjecucion):
    """La configuración local no se puede usar. El sistema queda en LOCAL."""


class EscrituraBloqueada(ErrorEjecucion):
    """El cliente impidió una escritura antes de que saliera de la PC."""


class DestinoNoPermitido(ErrorEjecucion):
    """Host, entorno, cuenta o redirección distintos de los permitidos."""


class PresupuestoAgotado(ErrorEjecucion):
    """El presupuesto local de lecturas no admite otro GET en este momento."""


class CandadoOcupado(ErrorEjecucion):
    """Otro proceso ya opera este entorno y esta cuenta."""


class EntradaBloqueada(ErrorEjecucion):
    """El registro durable rechazó una intención nueva. `motivo` dice por qué."""

    def __init__(self, motivo):
        super().__init__(motivo)
        self.motivo = motivo


class ErrorSinEnvio(ErrorEjecucion):
    """La solicitud no llegó a salir: falló la conexión antes de enviarla."""


class ErrorIncierto(ErrorEjecucion):
    """No se sabe si la plataforma procesó la solicitud.

    Timeout, corte después de enviar, respuesta 5xx o cuerpo incompleto. Nunca
    se resuelve con una orden nueva: se busca la existente por identificador.
    """


class ErrorRechazo(ErrorEjecucion):
    """La plataforma respondió que no procesó la solicitud."""

    def __init__(self, http, codigo, mensaje, request_id=None, rule_id=None, order_id=None,
                 detalles=None, retry_after=None):
        super().__init__(f"HTTP {http} {codigo}: {mensaje}")
        self.http = http
        self.codigo = codigo
        self.mensaje = mensaje
        self.request_id = request_id
        self.rule_id = rule_id
        self.order_id = order_id
        self.detalles = detalles
        self.retry_after = retry_after


class ErrorConflicto(ErrorRechazo):
    """HTTP 409: conflicto de idempotencia, de client_order_id o de estado."""


class ErrorLimite(ErrorRechazo):
    """HTTP 429: límite de solicitudes. `retry_after` en segundos si se informó."""
