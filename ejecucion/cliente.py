"""Clientes REST de MyFundedPerps, uno por entorno. Solo la API pública documentada.

Controles que se aplican antes de que salga cualquier solicitud:
  · host fijo del entorno, HTTPS, ruta bajo /v1 y sin redirecciones;
  · prefijo de la clave igual al del entorno (no demuestra permisos);
  · `GET /v1` sin clave debe informar el entorno esperado antes de usar la clave;
  · toda operación lleva la única cuenta permitida;
  · el cliente de solo lectura no tiene métodos de escritura y rechaza todo lo
    que no sea GET, aunque la clave permitiera operar;
  · las aperturas exigen autorización vigente (en Live: sesión armada).

No hay cancelación masiva, cierre masivo ni inversión de posición: esos
endpoints existen en la plataforma y este cliente no los implementa.
"""
from collections import deque
import re
import time
from urllib.parse import quote, urlencode

from . import VERSION
from .errores import (DestinoNoPermitido, ErrorConflicto, ErrorEjecucion, ErrorIncierto, ErrorLimite,
                      ErrorRechazo, ErrorSinEnvio, EscrituraBloqueada, PresupuestoAgotado)
from .formato import canonico, leer_json
from .modos import ENTORNO_LIVE, ENTORNO_SANDBOX, LIVE, LIVE_READ_ONLY, SANDBOX
from .secretos import Secreto, redactar

AGENTE = f"AscentLab/{VERSION}"
ID_SEGURO = re.compile(r"[A-Za-z0-9_.:|\-]{1,128}")
RESERVA_HORA = 10      # lecturas por hora que solo puede gastar una conciliación crítica
RESERVA_MINUTO = 5


class PresupuestoGET:
    """Cuenta local de los GET con clave. La plataforma no informa la cuota restante.

    Sandbox admite 30 por minuto y 60 por hora. Live, 60 y 120. Por eso el
    estado se sigue por el flujo de cuenta y las lecturas REST se reservan para
    conciliar. Las lecturas no críticas dejan una reserva para las de emergencia.
    """

    def __init__(self, entorno, reloj=time.time, previas=(), al_consumir=None):
        self.por_minuto, self.por_hora = entorno.get_por_minuto, entorno.get_por_hora
        self.reloj = reloj
        self._marcas = deque(sorted(previas))
        self._al_consumir = al_consumir     # persiste el consumo entre arranques

    def _usadas(self):
        ahora = self.reloj()
        while self._marcas and self._marcas[0] <= ahora - 3600:
            self._marcas.popleft()
        return sum(1 for t in self._marcas if t > ahora - 60), len(self._marcas)

    def disponible(self, critico=False):
        minuto, hora = self._usadas()
        if critico:
            return minuto < self.por_minuto and hora < self.por_hora
        return minuto < self.por_minuto - RESERVA_MINUTO and hora < self.por_hora - RESERVA_HORA

    def consumir(self, critico=False):
        if not self.disponible(critico):
            raise PresupuestoAgotado("Presupuesto local de lecturas agotado. Se espera antes de volver a consultar.")
        self._marcas.append(self.reloj())
        if self._al_consumir:
            self._al_consumir(self._marcas[-1])

    def marcas(self):
        self._usadas()
        return list(self._marcas)


class Autorizacion:
    """Qué puede enviar la sesión. Vive solo en memoria: nunca se guarda para otro arranque.

    `abrir` habilita entradas nuevas. `reducir` habilita cancelar entradas propias,
    restablecer protecciones y cerrar la exposición gestionada. Desarmar quita
    `abrir` y conserva `reducir`, para que la emergencia siga disponible.
    """

    def __init__(self, modo, cuenta=None, nivel=None, abrir=False, reducir=False):
        self.modo, self.cuenta, self.nivel = modo, cuenta, nivel
        self._abrir, self._reducir = bool(abrir), bool(reducir)
        self.causa = None if abrir else "sin armar"

    @property
    def abrir(self):
        return self._abrir

    @property
    def reducir(self):
        return self._reducir

    def armar(self, cuenta, nivel):
        """Solo lo llama `armado.armar_live` después de la confirmación interactiva."""
        self.cuenta, self.nivel, self._abrir, self.causa = cuenta, nivel, True, None

    def desarmar(self, causa):
        cambio = self._abrir
        self._abrir = False
        self.causa = causa
        return cambio

    def describir(self):
        return "ARMADO" if self._abrir else f"DESARMADO ({self.causa})"


class ClienteLectura:
    """Lecturas de la API. No tiene métodos de escritura."""

    ENTORNO = None
    ESCRIBE = False

    def __init__(self, clave, transporte, presupuesto=None, reloj=time.time):
        if self.ENTORNO is None:
            raise ErrorEjecucion("Usá un cliente de un entorno concreto")
        if not isinstance(clave, Secreto) or clave.prefijo != self.ENTORNO.prefijo:
            raise DestinoNoPermitido(
                f"La clave no corresponde al entorno {self.ENTORNO.nombre}. No se envió ninguna solicitud.")
        self.entorno = self.ENTORNO
        self._clave = clave
        self.transporte = transporte
        self.presupuesto = presupuesto or PresupuestoGET(self.ENTORNO, reloj)
        self.cuenta = None
        self._entorno_verificado = False

    # ── transporte ───────────────────────────────────────────────────────────────────────
    def _pedir(self, metodo, ruta, consulta=None, cuerpo=None, idem=None, con_clave=True,
               presupuestado=True, critico=False, timeout=15):
        if metodo != "GET" and not self.ESCRIBE:
            raise EscrituraBloqueada("Este cliente es de solo lectura. La escritura no salió de la PC.")
        if metodo not in ("GET", "POST", "PUT", "DELETE") or not ruta.startswith("/v1"):
            raise DestinoNoPermitido("Ruta o método fuera de la API documentada")
        if con_clave and not self._entorno_verificado:
            self.verificar_entorno()
        if consulta:
            ruta += "?" + urlencode(consulta)
        cabeceras = {"Accept": "application/json", "User-Agent": AGENTE}
        datos = None
        if cuerpo is not None:
            texto = cuerpo if isinstance(cuerpo, str) else canonico(cuerpo)
            datos = texto.encode("utf-8")
            cabeceras["Content-Type"] = "application/json"
        if idem:
            cabeceras["Idempotency-Key"] = idem
        if con_clave:
            if metodo == "GET" and presupuestado:
                self.presupuesto.consumir(critico)
            cabeceras["Authorization"] = "Bearer " + self._clave.revelar()
        try:
            respuesta = self.transporte.enviar(metodo, self.entorno.host, ruta, cabeceras, datos, timeout)
        except (ErrorSinEnvio, ErrorIncierto):
            raise
        except Exception as error:      # un transporte nunca debe filtrar cabeceras en su mensaje
            raise ErrorIncierto(f"Fallo de transporte ({type(error).__name__})") from None
        finally:
            cabeceras.pop("Authorization", None)
        return self._interpretar(respuesta)

    def _interpretar(self, r):
        if 300 <= r.estado < 400:
            raise DestinoNoPermitido("La plataforma respondió con una redirección. No se sigue ni se reenvía la clave.")
        try:
            dato = leer_json(r.cuerpo) if r.cuerpo else None
        except (ValueError, UnicodeDecodeError):
            dato = None
        if 200 <= r.estado < 300:
            if not isinstance(dato, dict) or "data" not in dato:
                raise ErrorIncierto(f"Respuesta HTTP {r.estado} incompleta o ilegible")
            return dato, r.estado
        error = dato.get("error") if isinstance(dato, dict) and isinstance(dato.get("error"), dict) else {}
        codigo = redactar(str(error.get("code") or f"http_{r.estado}"))[:80]
        mensaje = redactar(str(error.get("message") or "Sin detalle"))[:300]
        espera = None
        try:
            espera = max(1, int(r.cabeceras.get("retry-after", "")))
        except (TypeError, ValueError):
            pass
        if r.estado >= 500:
            raise ErrorIncierto(f"HTTP {r.estado} {codigo}")
        datos = dict(http=r.estado, codigo=codigo, mensaje=mensaje,
                     request_id=error.get("request_id") or r.cabeceras.get("x-request-id"),
                     rule_id=error.get("rule_id"), order_id=error.get("order_id"),
                     detalles=error.get("details"), retry_after=espera)
        if r.estado == 429:
            raise ErrorLimite(**datos)
        if r.estado == 409:
            raise ErrorConflicto(**datos)
        raise ErrorRechazo(**datos)

    @staticmethod
    def _id(valor):
        if not isinstance(valor, str) or not ID_SEGURO.fullmatch(valor):
            raise DestinoNoPermitido("Identificador con formato no admitido")
        return quote(valor, safe="")

    def _cuenta(self):
        if not self.cuenta:
            raise DestinoNoPermitido("Todavía no se fijó la única cuenta permitida")
        return self.cuenta

    def _de_la_cuenta(self, objeto):
        """Una orden o posición de otra cuenta nunca se acepta como propia."""
        if isinstance(objeto, dict) and objeto.get("account_id") not in (None, self._cuenta()):
            raise DestinoNoPermitido("La plataforma devolvió un objeto de otra cuenta")
        return objeto

    # ── identidad del entorno y de la cuenta ─────────────────────────────────────────────
    def verificar_entorno(self):
        """`GET /v1` no lleva clave. Si el entorno no es el esperado, la clave nunca se envía."""
        dato, _ = self._pedir("GET", "/v1", con_clave=False)
        informado = dato["data"].get("environment") if isinstance(dato["data"], dict) else None
        if informado != self.entorno.api:
            raise DestinoNoPermitido(
                f"El host informó el entorno {informado!r} y se esperaba {self.entorno.api!r}. No se usó la clave.")
        self._entorno_verificado = True
        return dato["data"]

    def cuentas(self):
        dato, _ = self._pedir("GET", "/v1/accounts")
        return list(dato["data"])

    def fijar_cuenta(self, cuenta):
        if not isinstance(cuenta, str) or not ID_SEGURO.fullmatch(cuenta):
            raise DestinoNoPermitido("Identificador de cuenta con formato no admitido")
        self.cuenta = cuenta

    # ── lecturas ─────────────────────────────────────────────────────────────────────────
    def cuenta_detalle(self, critico=False):
        dato, _ = self._pedir("GET", f"/v1/accounts/{self._id(self._cuenta())}", critico=critico)
        if dato["data"].get("id") != self.cuenta:
            raise DestinoNoPermitido("La plataforma devolvió otra cuenta")
        return dato["data"]

    def politica(self, critico=False):
        dato, _ = self._pedir("GET", f"/v1/accounts/{self._id(self._cuenta())}/trading-policy", critico=critico)
        return self._de_la_cuenta(dato["data"])

    def copias(self):
        dato, _ = self._pedir("GET", "/v1/copy-trading")
        return list(dato["data"])

    def bloqueos_trader(self):
        dato, _ = self._pedir("GET", "/v1/trader-lockout")
        return list(dato["data"])

    def calendario(self):
        dato, _ = self._pedir("GET", "/v1/economic-calendar")
        return dato["data"]

    def mercados(self):
        """Catálogo público. No lleva clave y no consume el presupuesto por clave."""
        dato, _ = self._pedir("GET", "/v1/markets", con_clave=False)
        return list(dato["data"])

    def cotizacion(self, market_id, lado, cantidad, critico=False):
        dato, _ = self._pedir("GET", f"/v1/markets/{self._id(market_id)}/quote",
                              consulta={"side": lado, "size": canonico(cantidad)}, critico=critico)
        return dato["data"]

    def ordenes_activas(self, critico=False):
        dato, _ = self._pedir("GET", "/v1/orders", consulta={"account_id": self._cuenta(), "status": "working"},
                              critico=critico)
        return [self._de_la_cuenta(o) for o in dato["data"]]

    def orden(self, order_id, critico=False):
        dato, _ = self._pedir("GET", f"/v1/orders/{self._id(order_id)}", critico=critico)
        return self._de_la_cuenta(dato["data"])

    def orden_por_cliente(self, client_order_id, critico=True):
        """Búsqueda documentada para recuperar una respuesta perdida. Lista vacía si no existe."""
        dato, _ = self._pedir("GET", "/v1/orders", consulta={"client_order_id": client_order_id}, critico=critico)
        return [self._de_la_cuenta(o) for o in dato["data"]]

    def posiciones(self, critico=False):
        dato, _ = self._pedir("GET", "/v1/positions", consulta={"account_id": self._cuenta(), "status": "open"},
                              critico=critico)
        return [self._de_la_cuenta(p) for p in dato["data"]]

    def posicion(self, position_id, critico=False):
        dato, _ = self._pedir("GET", f"/v1/positions/{self._id(position_id)}", critico=critico)
        return self._de_la_cuenta(dato["data"])

    def fills(self, cursor=None, limite=100, critico=False):
        """Página de ejecuciones, la más reciente primero. Devuelve (items, hay_mas, cursor)."""
        consulta = {"account_id": self._cuenta(), "limit": str(limite)}
        if cursor:
            consulta["cursor"] = cursor
        dato, _ = self._pedir("GET", "/v1/fills", consulta=consulta, critico=critico)
        return ([self._de_la_cuenta(f) for f in dato["data"]], bool(dato.get("has_more")),
                dato.get("next_cursor"))


class ClienteOperador(ClienteLectura):
    """Agrega las escrituras de la primera versión: entrada, cancelación, cierre y salidas."""

    ESCRIBE = True

    def __init__(self, clave, transporte, autorizacion, presupuesto=None, reloj=time.time):
        super().__init__(clave, transporte, presupuesto, reloj)
        self.autorizacion = autorizacion

    def _exigir(self, permiso):
        if not getattr(self.autorizacion, permiso, False):
            raise EscrituraBloqueada(
                "La sesión no está armada para abrir." if permiso == "abrir"
                else "La sesión no está autorizada para operar esta cuenta.")
        if self.autorizacion.cuenta != self._cuenta():
            raise EscrituraBloqueada("La autorización corresponde a otra cuenta.")

    def crear_orden(self, cuerpo, idem):
        """`POST /v1/orders`. `cuerpo` es el texto canónico guardado antes de enviar."""
        self._exigir("abrir")
        contenido = leer_json(cuerpo)
        if contenido.get("account_id") != self._cuenta() or contenido.get("reduce_only"):
            raise DestinoNoPermitido("La entrada no corresponde a la cuenta permitida")
        if not contenido.get("stop_loss_price") or not contenido.get("take_profit_price"):
            raise EscrituraBloqueada("No se abre sin stop y objetivo nativos adjuntos.")
        dato, estado = self._pedir("POST", "/v1/orders", cuerpo=cuerpo, idem=idem)
        return self._de_la_cuenta(dato["data"]), estado

    def cancelar_orden(self, order_id):
        """`DELETE /v1/orders/{id}`. Una cancelación aceptada no prueba que no hubo fill."""
        self._exigir("reducir")
        dato, _ = self._pedir("DELETE", f"/v1/orders/{self._id(order_id)}")
        return dato["data"]

    def cerrar_posicion(self, position_id, cuerpo, idem):
        """`POST /v1/positions/{id}/close`. La plataforma deriva lado y reducción de la posición."""
        self._exigir("reducir")
        dato, estado = self._pedir("POST", f"/v1/positions/{self._id(position_id)}/close", cuerpo=cuerpo, idem=idem)
        return self._de_la_cuenta(dato["data"]), estado

    def salidas_posicion(self, position_id, cuerpo):
        """`PUT /v1/positions/{id}/exit-orders`. Restablece stop u objetivo de una posición."""
        self._exigir("reducir")
        dato, _ = self._pedir("PUT", f"/v1/positions/{self._id(position_id)}/exit-orders", cuerpo=cuerpo)
        return self._de_la_cuenta(dato["data"])


class ClienteSandbox(ClienteOperador):
    ENTORNO = ENTORNO_SANDBOX


class ClienteSandboxLectura(ClienteLectura):
    ENTORNO = ENTORNO_SANDBOX


class ClienteLiveLectura(ClienteLectura):
    """LIVE_READ_ONLY. Las escrituras están bloqueadas por el cliente, no por la clave."""
    ENTORNO = ENTORNO_LIVE


class ClienteLive(ClienteOperador):
    """LIVE. Cada apertura exige que la autorización de la sesión esté armada."""
    ENTORNO = ENTORNO_LIVE


def cliente_de(modo, clave, transporte, autorizacion=None, **kw):
    if modo == SANDBOX:
        return ClienteSandbox(clave, transporte, autorizacion, **kw)
    if modo == LIVE_READ_ONLY:
        return ClienteLiveLectura(clave, transporte, **kw)
    if modo == LIVE:
        return ClienteLive(clave, transporte, autorizacion, **kw)
    raise ErrorEjecucion("LOCAL no usa un cliente externo")
