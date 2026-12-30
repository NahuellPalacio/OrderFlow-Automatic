"""Canal privado de cuenta: secuencia, huecos, silencio, replay y reconexión.

Contrato de account-streaming y asyncapi.yaml (2026-12-24):
  hello → un snapshot por cuenta → snapshot_end → eventos con `seq` consecutivo.
  Heartbeat cada 15 s. Sin ningún frame durante 45 s la conexión se da por muerta.
  Reanudación: ?resume=<stream_id>&last_seq=<seq>&since=<time>.

`ProcesadorFlujo` no usa red ni hilos: recibe frames ya interpretados y avisa
al ejecutor. Ante un hueco, un silencio o un replay incompleto informa que el
flujo no es coherente; el ejecutor bloquea entradas hasta recuperar un estado
completo. El canal de cuenta no informa la equity por variación de precio.
"""
import json
import random
import time
from urllib.parse import urlencode

from .errores import DestinoNoPermitido, ErrorEjecucion
from .formato import leer_json

SILENCIO_MAXIMO = 45
NO_REINTENTAR = (4001,)             # clave revocada, sesión vencida o sandbox vencido
REINICIO = "reinicio"
RAPIDOS = (REINICIO, 1012, 4008)    # reinicio del servicio, cliente lento o estado completo pedido


class ReinicioDeFlujo(Exception):
    """El procesador pide una conexión nueva sin reanudar, para recibir un snapshot completo."""


class ProcesadorFlujo:
    def __init__(self, ejecutor, libro, entorno, cuenta, reloj=time.time):
        self.ej, self.libro, self.entorno, self.cuenta, self.reloj = ejecutor, libro, entorno, cuenta, reloj
        previo = libro.cursor() or {}
        self.stream_id = previo.get("stream_id")
        self.last_seq = previo.get("last_seq")
        self.since = previo.get("since")
        self.ultimo_frame = None
        self.al_dia = False
        self.causa = "Sin conectar"
        self.origen_conectado = True
        self.otras_cuentas = set()
        self._esperando_fin = False
        self._con_since = False
        self._cuenta_vista = False
        self._fills_al_dia = True

    # ── reanudación ──────────────────────────────────────────────────────────────────────
    def consulta_de_reanudacion(self):
        """Parámetros para reanudar, o {} si no hay un punto previo. `since` habilita el replay."""
        if self.stream_id and self.last_seq and self.since:
            return {"resume": self.stream_id, "last_seq": str(self.last_seq), "since": str(self.since)}
        return {}

    def al_conectar(self, con_since):
        self._con_since = bool(con_since)
        self.ultimo_frame = self.reloj()
        self._fijar(False, "Conectando: se espera el estado completo")

    def al_desconectar(self, causa):
        self._fijar(False, causa)

    def olvidar(self):
        """Se descarta el punto de reanudación: la próxima conexión trae un snapshot nuevo."""
        self.stream_id = self.last_seq = None
        self.libro.guardar_cursor(stream_id=None, last_seq=None)

    def _fijar(self, ok, causa=""):
        self.al_dia, self.causa = ok, causa
        self.ej.al_flujo(ok and self.origen_conectado, causa if not ok else
                         ("" if self.origen_conectado else "El origen de la plataforma está reconectando"))

    def _guardar(self, seq, t=None):
        self.last_seq = seq
        if isinstance(t, int):
            self.since = t
        self.libro.guardar_cursor(stream_id=self.stream_id, last_seq=self.last_seq, since=self.since)

    # ── frames ───────────────────────────────────────────────────────────────────────────
    def procesar(self, frame):
        if not isinstance(frame, dict):
            return
        self.ultimo_frame = self.reloj()
        tipo = frame.get("type")
        if tipo == "hello":
            return self._hello(frame)
        if tipo == "heartbeat":
            conectado = frame.get("upstream_connected") is not False
            if conectado != self.origen_conectado:
                self.origen_conectado = conectado
                self._fijar(self.al_dia, self.causa)
            return
        if tipo in ("pong", "notice"):
            if tipo == "notice" and frame.get("code") == "accounts_truncated":
                self._fijar(False, "La clave alcanza más cuentas de las que el flujo puede seguir")
            return
        if tipo == "error":
            self._fijar(False, f"Error del flujo: {str(frame.get('code'))[:60]}")
            return
        if tipo == "reconnect":
            raise ReinicioDeFlujo("La plataforma pidió reconectar")
        seq = frame.get("seq")
        if type(seq) is not int:
            return
        if self.last_seq is not None and seq <= self.last_seq:
            return                      # repetido: ya se procesó
        if self.last_seq is not None and seq != self.last_seq + 1:
            # Hueco de secuencia: lo perdido no se puede inferir. Se pide un estado completo.
            self._fijar(False, f"Hueco de secuencia: se esperaba {self.last_seq + 1} y llegó {seq}")
            self.olvidar()
            raise ReinicioDeFlujo("Hueco de secuencia")
        if tipo == "snapshot":
            self._snapshot(frame)
        elif tipo == "snapshot_end":
            self._fin_de_snapshot(frame)
        else:
            self._evento(tipo, frame)
        self._guardar(seq, frame.get("time"))

    def _hello(self, frame):
        if frame.get("environment") != self.entorno.api:
            self._fijar(False, "El flujo informó otro entorno")
            raise DestinoNoPermitido("El canal de cuenta informó un entorno distinto del esperado")
        reanudado = frame.get("resumed") is True
        if not reanudado or frame.get("stream_id") != self.stream_id:
            # Flujo nuevo: la secuencia empieza de nuevo y llega un snapshot por cuenta.
            self.stream_id, self.last_seq = frame.get("stream_id"), None
            self._esperando_fin, self._cuenta_vista, self._fills_al_dia = True, False, True
            self._fijar(False, "Flujo nuevo: se espera el estado completo")
        else:
            self._esperando_fin = False
            self._fijar(True)
        self.libro.guardar_cursor(stream_id=self.stream_id, last_seq=self.last_seq)

    def _snapshot(self, frame):
        if frame.get("account_id") != self.cuenta:
            self.otras_cuentas.add(frame.get("account_id"))
            return
        # El snapshot es el estado completo de la cuenta. El ejecutor compara `latest_fill`
        # con el último fill procesado y, si difiere, recorre el histórico paginado.
        self._cuenta_vista = True
        self._fills_al_dia = self.ej.al_snapshot(frame) is not False
        if not self._esperando_fin:
            self._fijar(self._fills_al_dia, "" if self._fills_al_dia else "Faltan fills por conciliar")

    def _fin_de_snapshot(self, frame):
        self._esperando_fin = False
        if not self._cuenta_vista:
            return self._fijar(False, "El flujo no informó la cuenta permitida")
        replay = frame.get("replay") if isinstance(frame.get("replay"), dict) else None
        incompleto = (replay is not None and (replay.get("complete") is False
                                              or self.cuenta in (replay.get("incomplete_accounts") or [])))
        if (incompleto or not self._con_since) and not self._fills_al_dia:
            # Replay incompleto o conexión sin `since`, y el histórico no se pudo recorrer.
            return self._fijar(False, "Replay incompleto: falta conciliar con el histórico de fills")
        self._fijar(True)

    def _evento(self, tipo, frame):
        if tipo == "price_alert":
            return
        if frame.get("account_id") != self.cuenta:
            self.otras_cuentas.add(frame.get("account_id"))
            return
        replay = frame.get("replay") is True
        if tipo == "order" and isinstance(frame.get("order"), dict):
            self.ej.al_orden(frame.get("event"), frame["order"], replay)
        elif tipo == "fill" and isinstance(frame.get("fill"), dict):
            self.ej.al_fill(frame["fill"], replay)
        elif tipo == "position" and isinstance(frame.get("position"), dict):
            self.ej.al_posicion(frame.get("event"), frame["position"], replay)
        elif tipo == "account":
            if frame.get("event") == "removed":
                self._fijar(False, "La cuenta dejó de estar al alcance de la clave")
            elif isinstance(frame.get("account"), dict):
                self.ej.al_cuenta(frame["account"], frame.get("changes") or ())

    def verificar_silencio(self):
        """True si la conexión debe darse por muerta: 45 s sin ningún frame."""
        if self.ultimo_frame is not None and self.reloj() - self.ultimo_frame > SILENCIO_MAXIMO:
            self._fijar(False, "Flujo silencioso: 45 s sin frames")
            return True
        return False


def abrir_websocket(url, clave):
    """Conexión real con el canal de cuenta. La clave viaja solo en la cabecera del upgrade."""
    from websockets.sync.client import connect
    return connect(url, additional_headers={"Authorization": "Bearer " + clave.revelar()},
                   open_timeout=12, close_timeout=5, proxy=None)


class FlujoCuenta:
    """Bucle de conexión del canal privado. La lógica vive en ProcesadorFlujo."""

    def __init__(self, entorno, clave, procesador, abrir=abrir_websocket, reloj=time.time, dormir=time.sleep):
        if clave.prefijo != entorno.prefijo:
            raise DestinoNoPermitido("La clave no corresponde al entorno del canal de cuenta")
        self.entorno, self._clave, self.procesador = entorno, clave, procesador
        self._abrir, self.reloj, self._dormir = abrir, reloj, dormir
        self.detenido = False
        self.fatal = None
        self.conexiones = 0
        self._ws = None

    def cortar(self):
        """Desconexión controlada: cierra la conexión actual. El bucle reconecta y reanuda."""
        ws = self._ws
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass

    def url(self):
        consulta = self.procesador.consulta_de_reanudacion()
        return self.entorno.flujo + ("?" + urlencode(consulta) if consulta else ""), bool(consulta)

    def detener(self):
        self.detenido = True

    def una_conexion(self, entre_frames=None):
        """Atiende una conexión hasta que se corta. Devuelve el código de cierre, si lo hubo."""
        url, con_since = self.url()
        if not url.startswith(self.entorno.flujo):
            raise DestinoNoPermitido("URL del canal de cuenta fuera de la permitida")
        self.conexiones += 1
        self.procesador.al_conectar(con_since)
        ws = self._ws = self._abrir(url, self._clave)
        codigo = None
        try:
            while not self.detenido:
                try:
                    crudo = ws.recv(timeout=1)
                except TimeoutError:
                    crudo = None
                if crudo is not None:
                    try:
                        frame = leer_json(crudo)
                    except (ValueError, UnicodeDecodeError):
                        frame = None
                    self.procesador.procesar(frame)
                if entre_frames:
                    entre_frames()
                if self.procesador.verificar_silencio():
                    break
        except ReinicioDeFlujo:
            codigo = REINICIO           # hueco o pedido de la plataforma: se reconecta enseguida
        except (DestinoNoPermitido, ErrorEjecucion):
            raise
        except Exception as error:      # cierre de la conexión u otro fallo del transporte
            codigo = getattr(getattr(error, "rcvd", None), "code", None) or getattr(error, "code", None)
        finally:
            try:
                ws.close()
            except Exception:
                pass
        self.procesador.al_desconectar("Conexión del flujo de cuenta cerrada")
        return codigo

    def correr(self, entre_frames=None):
        """Reconecta con retroceso y variación. No reintenta una clave rechazada."""
        espera = 1.0
        while not self.detenido:
            try:
                codigo = self.una_conexion(entre_frames)
            except DestinoNoPermitido as error:
                self.fatal = str(error)
                return
            except Exception as error:
                codigo = getattr(getattr(error, "response", None), "status_code", None)
                self.procesador.al_desconectar(f"No se pudo abrir el flujo ({type(error).__name__})")
                if codigo in (401, 403):
                    self.fatal = "La plataforma rechazó la clave o el acceso al canal de cuenta"
                    return
            if codigo in NO_REINTENTAR:
                self.fatal = "La plataforma cerró el canal: clave revocada, sesión vencida o sandbox vencido"
                self.procesador.al_desconectar(self.fatal)
                return
            if self.detenido:
                return
            # Reinicio del servicio, cliente lento o hueco: reconexión inmediata. Todo lo demás
            # (cortes, capacidad, 429 o 503 en el upgrade): retroceso exponencial con variación.
            espera = 1.0 if codigo in RAPIDOS else min(30.0, espera * 2)
            self._dormir(espera + random.uniform(0, espera / 2))


def ping():
    return json.dumps({"op": "ping", "id": 1})
