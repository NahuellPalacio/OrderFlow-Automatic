"""Datos de mercado en vivo para el escáner. Solo lectura: nunca envía órdenes.

Una conexión persistente, suscripciones agrupadas por proveedor y una caché por
instrumento. Contrato del canal verificado en la documentación oficial el 24 de
diciembre de 2026:

- Cliente: `sub`, `unsub`, `req`. Servidor: `sub_ok`, `events`, `snapshot_end`, `sub_err`,
  `end`, `draining`, `res`, `err`. Los `events` traen `sub`, un texto opaco que se
  relaciona con la suscripción por el `sub_ok`.
- `ticks` entrega `kind` mark, mid o last sin filtro: acá se usa solo `mark` para las
  velas y los otros dos se guardan aparte. El canal `candles` no declara su tipo de
  precio, por eso no se usa para el piloto.
- `books` entrega instantáneas completas: se reemplaza el libro anterior.
- Límites: 32 símbolos por suscripción, 64 instrumentos con libro por conexión,
  30 históricos por minuto por clave y 4 a la vez, 5 conexiones por clave.

Las velas de marca se arman con los ticks de cada minuto UTC. El histórico se usa para
la ventana inicial y para reparar huecos, siempre dentro de la cuota.
"""
from decimal import Decimal as D, InvalidOperation
import json
import random
import threading
import time

from catalogo import PRIORITARIOS
import datos
from escaner import Libro, Observacion, movimiento

RETRASO = 12     # segundos que el piloto 0.3 espera para dar por cerrada una vela en la fuente

SIMBOLOS_POR_SUSCRIPCION = 32
LIBROS_POR_CONEXION = 64
HISTORIAL_POR_MINUTO = 30
RETENER_MINUTOS = 240
MAX_CAIDA_S = 600       # tras diez minutos sin conexión se detiene la corrida
MAX_NIVELES = 400       # niveles por lado que se miran de cada libro
MINUTOS_DE_LIBRO = 5    # un corte que se procesa tarde todavía encuentra su libro
REINTENTO_CORTO_S, REINTENTO_LARGO_S = 60, 600   # histórico fallido: dos rápidos y después espaciados
REINTENTABLES = ("retry shortly", "temporarily exhausted", "capacity exceeded")


class ErrorFlujo(RuntimeError):
    """Falla del canal de datos que impide seguir sin intervención."""


class CuotaAgotada(RuntimeError):
    def __init__(self, espera):
        super().__init__("Cuota de histórico agotada")
        self.espera = espera


class Cuota:
    """Ventana móvil para el histórico: nunca más de `por_minuto` pedidos en 60 segundos.

    Es más estricta que la cubeta con ráfaga que describe la guía oficial, así que cumple
    el límite con cualquiera de las dos lecturas. Las pausas no se reemplazan por pedidos
    sin límite.
    """

    def __init__(self, por_minuto, monotono=time.monotonic):
        if not 1 <= por_minuto <= HISTORIAL_POR_MINUTO:
            raise ValueError("Cuota fuera del límite oficial")
        self.por_minuto = por_minuto
        self._monotono = monotono
        self._pedidos = []
        self._bloqueo = 0.0
        self.usadas = 0

    def espera(self):
        """Segundos hasta poder pedir un histórico. Cero si ya se puede."""
        ahora = self._monotono()
        self._pedidos = [t for t in self._pedidos if t > ahora - 60]
        falta = 0.0 if len(self._pedidos) < self.por_minuto else self._pedidos[0] + 60 - ahora
        return max(falta, self._bloqueo - ahora, 0.0)

    def tomar(self):
        espera = self.espera()
        if espera > 0:
            raise CuotaAgotada(espera)
        self._pedidos.append(self._monotono())
        self.usadas += 1

    def frenar(self, segundos):
        """El servidor pidió esperar: no se insiste antes."""
        self._bloqueo = max(self._bloqueo, self._monotono() + segundos)


class Almacen:
    """Caché por instrumento. Arma velas de marca por minuto UTC y guarda el último libro."""

    def __init__(self):
        self._velas = {}      # clave -> {minuto: [o, h, l, c, primer_ms, ultimo_ms, de_historial]}
        self._libros = {}     # clave -> {minuto de corte: (ms, bids, asks)} tal como llegó
        self._interpretados = {}
        self.libros = 0
        self._otros = {}      # clave -> {"mid": (precio, ms), "last": (precio, ms)}
        self._corte = 0       # todo minuto anterior ya está cerrado y no cambia
        self._parciales = set()   # minutos observados a medias: solo los completa el histórico
        self._desde = 0           # primer minuto que se puede armar con marcas tras la última conexión
        self._candado = threading.Lock()
        self.ticks = self.tardios = self.duplicados = self.invalidos = self.omitidos = 0

    def tick(self, clave, clase, precio, ms):
        with self._candado:
            if clase != "mark":
                # Punto medio y último cruce no reemplazan a la marca: se guardan aparte.
                if clase in ("mid", "last"):
                    self._otros.setdefault(clave, {})[clase] = (precio, ms)
                return
            minuto = ms // 60000 * 60
            if minuto < self._corte:
                self.tardios += 1      # llegó después del corte: no altera una vela ya cerrada
                return
            if minuto < self._desde or minuto in self._parciales:
                # Minuto visto a medias por un arranque o una reconexión, o marca retenida que el
                # servidor repite al suscribir. Esos minutos solo los completa el histórico.
                self.omitidos += 1
                return
            self.ticks += 1
            serie = self._velas.setdefault(clave, {})
            v = serie.get(minuto)
            if v is None:
                serie[minuto] = [precio, precio, precio, precio, ms, ms, False]
                return
            v[1], v[2] = max(v[1], precio), min(v[2], precio)
            if ms < v[4]:
                v[0], v[4] = precio, ms
            if ms >= v[5]:
                v[3], v[5] = precio, ms

    def libro(self, clave, ms, bids, asks):
        """Guarda la última instantánea de cada minuto tal como llegó. Se interpreta recién en el corte.

        El canal puede mandar hasta un libro cada 150 ms por mercado: convertir cada uno
        a decimales sería trabajo inútil, porque el ranking mira uno por minuto.
        """
        with self._candado:
            minutos = self._libros.setdefault(clave, {})
            corte = -(-ms // 60000) * 60        # primer cierre de minuto que ya puede verlo
            previo = minutos.get(corte)
            if previo is None or ms >= previo[0]:
                minutos[corte] = (ms, bids, asks)
                self.libros += 1
                while len(minutos) > MINUTOS_DE_LIBRO:
                    del minutos[min(minutos)]

    def _libro(self, clave, corte):
        """Último libro con hora hasta `corte`: lo posterior no entra, igual que en las velas."""
        minutos = self._libros.get(clave) or {}
        previos = [m for m in minutos if m <= corte]
        if not previos:
            return None
        crudo = minutos[max(previos)]
        hecho = self._interpretados.get(clave)
        if hecho is not None and hecho[0] is crudo:
            return hecho[1]
        try:
            libro = Libro(crudo[0] / 1000, _niveles(crudo[1], True), _niveles(crudo[2], False))
        except (KeyError, TypeError, ValueError, IndexError, InvalidOperation):
            self.invalidos += 1
            libro = None
        self._interpretados[clave] = (crudo, libro)
        return libro

    def historial(self, clave, velas):
        """Agrega velas de histórico solo en minutos ausentes. Devuelve cuántas entraron."""
        with self._candado:
            serie = self._velas.setdefault(clave, {})
            nuevas = 0
            for t, v in velas.items():
                if t in serie:
                    self.duplicados += 1
                else:
                    serie[t] = [v.o, v.h, v.l, v.c, t * 1000, t * 1000 + 59999, True]
                    nuevas += 1
            return nuevas

    def olvidar_libro(self, clave):
        with self._candado:
            self._libros.pop(clave, None)

    def invalidar(self, desde, hasta):
        """Tras un arranque o un corte de conexión entre `desde` y `hasta` (segundos).

        Los minutos tocados no se arman con ticks: les faltarían precios. Quedan como
        hueco hasta que el histórico los complete. Los libros previos se descartan.
        """
        with self._candado:
            minuto = int(desde - 2) // 60 * 60
            while minuto <= hasta + 2:
                self._parciales.add(minuto)
                for serie in self._velas.values():
                    v = serie.get(minuto)
                    if v is not None and not v[6]:
                        del serie[minuto]
                minuto += 60
            self._libros.clear()
            self._desde = max(self._desde, int(hasta + 2) // 60 * 60 + 60)
            self._parciales = {m for m in self._parciales if m >= self._corte - 3600}

    def instantanea(self, corte, claves):
        """Copia inmutable de lo recibido a tiempo. Cierra los minutos anteriores al corte."""
        with self._candado:
            self._corte = max(self._corte, corte)
            salida = {}
            for clave in claves:
                serie = self._velas.get(clave, {})
                viejo = corte - RETENER_MINUTOS * 60
                for t in [t for t in serie if t < viejo]:
                    del serie[t]
                velas = tuple((t, *serie[t][:4]) for t in sorted(serie) if t < corte)
                salida[clave] = (velas, self._libro(clave, corte), dict(self._otros.get(clave, {})))
            return salida


def etapa_dos(mercados, cupo, corte, aj, movimientos=None, fijos=()):
    """Elige qué instrumentos tienen libro y ventana completa. Reproducible.

    Depende solo de sus argumentos: los fijos (posición y prioritarios) entran primero,
    una parte de los lugares va a los de mayor movimiento en la observación liviana y el
    resto rota por identificador cada `rotacion_min` minutos.
    """
    aptos = sorted((m for m in mercados if m.apto), key=lambda m: m.id)
    if len(aptos) <= cupo:
        return [m.simbolo for m in aptos]
    por_simbolo = {m.simbolo: m for m in aptos}
    elegidos = []
    for s in list(fijos) + [s for s in PRIORITARIOS]:
        if s in por_simbolo and s not in elegidos and len(elegidos) < cupo:
            elegidos.append(s)
    resto = [m for m in aptos if m.simbolo not in elegidos]
    libres = cupo - len(elegidos)
    movimientos = movimientos or {}
    con_dato = sorted((m for m in resto if movimientos.get(m.simbolo) is not None),
                      key=lambda m: (-movimientos[m.simbolo], m.id))
    por_movimiento = con_dato[:libres * aj.cupo_movimiento // 100]
    elegidos += [m.simbolo for m in por_movimiento]
    ronda = [m for m in resto if m not in por_movimiento]
    libres = cupo - len(elegidos)
    if ronda and libres > 0:
        inicio = (corte // (aj.rotacion_min * 60)) * libres % len(ronda)
        elegidos += [ronda[(inicio + i) % len(ronda)].simbolo for i in range(min(libres, len(ronda)))]
    return elegidos


def _detalle_historial(filas, desde, hasta):
    """Cuenta qué llegó en una ventana rechazada, sin copiar precios."""
    try:
        horas = [v["openTime"] // 1000 for v in filas if desde <= v["openTime"] // 1000 < hasta]
        abiertas = sorted(v["openTime"] // 1000 for v in filas
                          if desde <= v["openTime"] // 1000 < hasta and v.get("isFinal") is not True)
        primera = f" desde {time.strftime('%H:%MZ', time.gmtime(abiertas[0]))}" if abiertas else ""
        return (f"[{len(horas)} de {(hasta - desde) // 60} velas, {len(abiertas)} sin cerrar{primera}, "
                f"{len(horas) - len(set(horas))} repetidas]")
    except (KeyError, TypeError, ValueError):
        return ""


def _niveles(crudos, descendente):
    """Niveles (precio, cantidad) ordenados. Acepta la forma del canal o pares ya armados."""
    niveles = []
    for n in list(crudos)[:MAX_NIVELES]:        # el canal ya los manda del mejor al peor
        px, sz = (n["px"], n["sz"]) if isinstance(n, dict) else n
        niveles.append((D(str(px)), D(str(sz))))
    return tuple(sorted(niveles, key=lambda x: x[0], reverse=descendente))


class ClienteFlujo:
    """Habla el protocolo del canal de datos. `abrir()` devuelve un socket ya autenticado."""

    def __init__(self, abrir, almacen, cuota, reloj=time.time, dormir=time.sleep, azar=random.random):
        self._abrir, self.almacen, self.cuota = abrir, almacen, cuota
        self._reloj, self._dormir, self._azar = reloj, dormir, azar
        self._ws = None
        self._id = 0
        self._subs = {}        # id -> dict(canal, proveedor, codigos, estado, motivo)
        self._tokens = {}      # texto opaco `sub` -> id
        self._pedidos = {}     # id -> respuesta o None
        self._deseo = {"ticks": {}, "books": {}}
        self._candado = threading.RLock()
        self._hilo = None
        self._activo = False
        self.proveedores = {}
        self.reconexiones = 0
        self.rechazos = []
        self.fatal = None
        self.drenando = False
        self.cuadros = 0
        self._ultimo = None    # hora local del último cuadro recibido
        self._caido = False
        self._proximo = self._desde_caida = 0.0
        self._pausa = 1.0

    # ── Conexión ──────────────────────────────────────────────────────────────────────
    def conectar(self):
        ws = self._abrir()
        with self._candado:
            self._ws = ws
            self._subs, self._tokens, self._pedidos = {}, {}, {}
            self.drenando = False
            self._marcar_corte()
            self._ultimo = self._reloj()
            for canal in ("ticks", "books"):
                for proveedor, codigos in sorted(self._deseo[canal].items()):
                    self._suscribir(canal, proveedor, sorted(codigos))

    def _marcar_corte(self):
        """Todo minuto tocado por un arranque o una caída queda para el histórico."""
        ahora = self._reloj()
        self.almacen.invalidar(self._ultimo if self._ultimo is not None else ahora, ahora)

    def iniciar_hilo(self):
        """Modo real: un hilo lee el socket sin pausa mientras el piloto calcula o espera a Codex."""
        self._activo = True
        self._hilo = threading.Thread(target=self._leer, name="flujo-datos", daemon=True)
        self._hilo.start()

    def cerrar(self):
        self._activo = False
        try:
            if self._ws is not None:
                self._ws.close()
        except Exception:
            pass

    def _aplicar(self, cuadro):
        """Un cuadro ilegible o inesperado se cuenta y se sigue: no es una caída de conexión."""
        try:
            self.procesar(json.loads(cuadro))
        except Exception:
            self.almacen.invalidos += 1

    def _leer(self):
        while self._activo and not self.fatal:
            if self._caido:
                self._dormir(max(0.05, self._proximo - self._reloj()))
                if self._activo:
                    self._intentar()
                continue
            try:
                cuadro = self._ws.recv()
            except Exception as error:
                if not self._activo or not self._caer(error):
                    return
                continue
            self._aplicar(cuadro)
            if self.drenando and not self._caer(ConnectionError("el servidor pidió reemplazar la conexión")):
                return

    def bombear(self):
        """Modo paso a paso: procesa lo que ya llegó, sin hilos. Para pruebas y simulaciones.

        Si la conexión está caída hace a lo sumo un intento y vuelve: el piloto nunca
        queda esperando a la red y sus cortes siguen en hora.
        """
        if self.fatal:
            raise self.fatal
        if self._caido and (self._reloj() < self._proximo or not self._intentar()):
            if self.fatal:
                raise self.fatal
            return
        while True:
            try:
                cuadro = self._ws.recv(timeout=0)
            except TimeoutError:
                return
            except Exception as error:
                if not self._caer(error):
                    raise self.fatal from None
                return
            self._aplicar(cuadro)
            if self.drenando:
                self._caer(ConnectionError("draining"))
                return

    def _caer(self, error):
        """Marca la conexión como caída. No insiste ante un rechazo de credenciales."""
        codigo = getattr(getattr(error, "response", None), "status_code", None)
        cierre = getattr(getattr(error, "rcvd", None), "code", None)
        if codigo in (400, 401, 403) or cierre in (4001, 4002, 4003, 4029):
            self.fatal = ErrorFlujo("El canal de datos rechazó la conexión. Revisá la clave de prueba.")
            return False
        try:
            self._ws.close()
        except Exception:
            pass
        with self._candado:
            for pedido in self._pedidos:
                self._pedidos[pedido] = {"op": "err", "id": pedido, "error": {"name": "Desconexion"}}
        if not self._caido:
            self._caido, self._desde_caida, self._pausa = True, self._reloj(), 1.0
        self._marcar_corte()
        self._proximo = self._reloj() + self._pausa + self._azar() * self._pausa / 2
        return True

    def _intentar(self):
        """Un intento de reconexión. Retroceso exponencial con azar, hasta 30 segundos."""
        try:
            self.conectar()
        except Exception as error:
            codigo = getattr(getattr(error, "response", None), "status_code", None)
            if codigo in (400, 401, 403) or self._reloj() - self._desde_caida > MAX_CAIDA_S:
                self.fatal = ErrorFlujo("No se recuperó la conexión de datos.")
                return False
            self._pausa = min(30.0, self._pausa * 2)
            self._proximo = self._reloj() + self._pausa + self._azar() * self._pausa / 2
            self._marcar_corte()
            return False
        self._caido = False
        self.reconexiones += 1
        return True

    # ── Suscripciones ─────────────────────────────────────────────────────────────────
    def _enviar(self, cuadro):
        self._ws.send(json.dumps(cuadro, separators=(",", ":")))

    def _suscribir(self, canal, proveedor, codigos):
        for i in range(0, len(codigos), SIMBOLOS_POR_SUSCRIPCION):
            grupo = codigos[i:i + SIMBOLOS_POR_SUSCRIPCION]
            with self._candado:
                self._id += 1
                ident = self._id
                self._subs[ident] = dict(canal=canal, proveedor=proveedor, codigos=grupo,
                                         estado="pendiente", motivo=None)
            self._enviar({"op": "sub", "id": ident, "channel": canal,
                          "payload": {"symbols": grupo, "providers": [proveedor]}})

    def desear(self, canal, pares):
        """Fija el conjunto de (proveedor, código) de un canal. Solo cambia lo que difiere."""
        nuevo = {}
        for proveedor, codigo in pares:
            nuevo.setdefault(proveedor, set()).add(codigo)
        if canal == "books" and sum(len(v) for v in nuevo.values()) > LIBROS_POR_CONEXION:
            raise ValueError("Más libros que el límite por conexión")
        previo = self._deseo[canal]
        self._deseo[canal] = nuevo
        if self._ws is None or self._caido:
            return
        for proveedor in sorted(set(previo) | set(nuevo)):
            if previo.get(proveedor) == nuevo.get(proveedor):
                continue
            # Primero se libera y después se pide: nunca se supera el cupo de instrumentos.
            with self._candado:
                viejas = [i for i, s in self._subs.items()
                          if s["canal"] == canal and s["proveedor"] == proveedor and s["estado"] != "baja"]
                for ident in viejas:
                    self._subs[ident]["estado"] = "baja"
            for ident in viejas:
                self._enviar({"op": "unsub", "id": ident})
            if canal == "books":
                for codigo in previo.get(proveedor, set()) - nuevo.get(proveedor, set()):
                    self.almacen.olvidar_libro((proveedor, codigo))
            if nuevo.get(proveedor):
                self._suscribir(canal, proveedor, sorted(nuevo[proveedor]))

    # ── Entrada ───────────────────────────────────────────────────────────────────────
    def procesar(self, cuadro):
        """Aplica un cuadro del servidor. Los tipos desconocidos se ignoran, como pide la guía."""
        self.cuadros += 1
        if not self._caido:
            self._ultimo = self._reloj()
        op = cuadro.get("op") if isinstance(cuadro, dict) else None
        if op == "events":
            ident = self._tokens.get(cuadro.get("sub"))
            sub = self._subs.get(ident)
            if sub is None or sub["estado"] == "baja":
                return
            for e in cuadro.get("events") or ():
                try:
                    clave = (e["provider"], e["symbol"])
                    if sub["canal"] == "ticks":
                        self.almacen.tick(clave, e["kind"], D(str(e["price"])), int(e["time"]))
                    elif sub["canal"] == "books":
                        if not isinstance(e["bids"], list) or not isinstance(e["asks"], list):
                            raise ValueError("libro sin niveles")
                        self.almacen.libro(clave, int(e["time"]), e["bids"], e["asks"])
                except (KeyError, TypeError, ValueError, InvalidOperation):
                    self.almacen.invalidos += 1
        elif op == "sub_ok":
            with self._candado:
                sub = self._subs.get(cuadro.get("id"))
                if sub is not None and sub["estado"] == "pendiente":
                    sub["estado"] = "activa"
                    self._tokens[cuadro.get("sub")] = cuadro.get("id")
        elif op in ("sub_err", "end"):
            with self._candado:
                sub = self._subs.get(cuadro.get("id"))
                if sub is not None and sub["estado"] != "baja":
                    error = cuadro.get("error") if isinstance(cuadro.get("error"), dict) else {}
                    sub["estado"] = "rechazada"
                    sub["motivo"] = str(error.get("reason") or error.get("message") or op)[:200]
                    self.rechazos.append({"canal": sub["canal"], "proveedor": sub["proveedor"],
                                          "codigos": list(sub["codigos"]), "motivo": sub["motivo"]})
        elif op in ("res", "err"):
            with self._candado:
                if cuadro.get("id") in self._pedidos:
                    self._pedidos[cuadro["id"]] = cuadro
        elif op == "draining":
            self.drenando = True

    def reintentar_rechazos(self):
        """Vuelve a pedir lo que el servidor rechazó por capacidad momentánea."""
        with self._candado:
            pendientes = [(i, s) for i, s in self._subs.items() if s["estado"] == "rechazada"
                          and any(r in (s["motivo"] or "") for r in REINTENTABLES)]
            for ident, s in pendientes:
                s["estado"] = "baja"
        for _, s in pendientes:
            self._suscribir(s["canal"], s["proveedor"], s["codigos"])
        return len(pendientes)

    def sin_cobertura(self):
        """(proveedor, código) de suscripciones rechazadas de forma definitiva, con su motivo."""
        with self._candado:
            return {(s["proveedor"], c): s["motivo"] for s in self._subs.values()
                    if s["estado"] == "rechazada" for c in s["codigos"]}

    # ── Pedidos ───────────────────────────────────────────────────────────────────────
    def pedir(self, metodo, carga=None, plazo=10.0):
        with self._candado:
            self._id += 1
            ident = self._id
            self._pedidos[ident] = None
        cuadro = {"op": "req", "id": ident, "method": metodo}
        if carga is not None:
            cuadro["payload"] = carga
        limite = self._reloj() + plazo
        try:
            try:
                if self._caido:
                    raise ConnectionError("conexión en recuperación")
                self._enviar(cuadro)
            except (ConnectionError, OSError) as error:
                # Sin conexión: quien pidió decide si reintenta. El piloto no queda esperando.
                if self._hilo is None:
                    if not self._caido and not self._caer(error):
                        raise self.fatal from None
                    self.bombear()
                raise TimeoutError(f"Sin conexión para {metodo}") from None
            while self._pedidos.get(ident) is None:
                if self.fatal:
                    raise self.fatal
                if self._reloj() >= limite:
                    raise TimeoutError(f"Sin respuesta de {metodo}")
                if ident not in self._pedidos:
                    raise TimeoutError(f"Conexión reemplazada durante {metodo}")
                if self._hilo is None:
                    self.bombear()
                    if self._pedidos.get(ident) is None:
                        self._dormir(0.05)
                else:
                    self._dormir(0.02)
            return self._pedidos[ident]
        finally:
            with self._candado:
                self._pedidos.pop(ident, None)

    def hora_servidor(self):
        r = self.pedir("ping")
        valor = r.get("result")
        if isinstance(valor, dict):
            valor = valor.get("time", valor.get("serverTime"))
        if r.get("op") != "res" or type(valor) not in (int, float):
            raise ValueError("Revisá la sincronización del reloj de la PC y la conexión.")
        return valor / 1000

    def historial(self, nombre, proveedor, codigo, desde, hasta):
        """Velas de marca cerradas de [desde, hasta). Respeta la cuota y valida la identidad."""
        self.cuota.tomar()
        carga = dict(provider=proveedor, symbol=codigo, interval="1m", limit=(hasta - desde) // 60,
                     priceKind="mark", startTime=desde * 1000, endTime=hasta * 1000 - 1)
        r = self.pedir("candles.history", carga, plazo=15.0)
        if r.get("op") == "err":
            error = r.get("error") if isinstance(r.get("error"), dict) else {}
            espera = error.get("retryAfterMs")
            if isinstance(espera, (int, float)) and espera > 0:
                self.cuota.frenar(espera / 1000)
                raise CuotaAgotada(espera / 1000)
            raise ValueError(f"La fuente rechazó el histórico de marca de {nombre}.")
        try:
            velas = datos.procesar(r, r.get("id"), nombre, desde, hasta)
        except ValueError as error:
            raise ValueError(f"{error} {_detalle_historial(r.get('result'), desde, hasta)}".strip()) from None
        self.almacen.historial((proveedor, codigo), velas)
        return len(velas)


class Fuente:
    """Une catálogo, cliente y caché. Entrega una instantánea inmutable por corte."""

    def __init__(self, cliente, mercados, aj, reloj=time.time, dormir=time.sleep, paso=1.0):
        self.cliente, self.aj = cliente, aj
        self._paso = paso              # cada cuánto se revisa la conexión mientras se espera
        self.mercados = sorted(mercados, key=lambda m: m.id)
        self.aptos = [m for m in self.mercados if m.apto]
        self._por_simbolo = {m.simbolo: m for m in self.mercados}
        self._reloj, self._dormir = reloj, dormir
        self.etapa2 = []
        self._pendientes = []          # símbolos que esperan su ventana por histórico
        self._sin_historial = {}       # símbolo -> (motivo, hora del intento, intentos fallidos)
        self.sin_cobertura = {}        # símbolo -> motivo del rechazo de la suscripción
        self._movimientos = {}
        self._rotacion = None
        self.incidentes = []
        self.historiales = 0

    def clave(self, simbolo):
        m = self._por_simbolo[simbolo]
        return (m.proveedor, m.codigo)

    def comprobar_reloj(self):
        """Rechaza una PC desincronizada antes de enviar datos al modelo."""
        antes = self._reloj()
        servidor = self.cliente.hora_servidor()
        despues = self._reloj()
        if not antes - 3 <= servidor <= despues + 3 or despues - antes > 8:
            raise ValueError("Revisá la sincronización del reloj de la PC y la conexión.")

    def preparar(self, plazo=240.0):
        """Arranque en frío. Devuelve el primer corte con las ventanas iniciales ya pedidas.

        El minuto en que se conecta queda a medias y no se arma con ticks. Se espera a
        que cierre, se piden por histórico las 30 velas previas de cada instrumento de
        la etapa 2 dentro de la cuota, y el primer corte es el minuto siguiente.
        """
        inicio = self._reloj()
        self.cliente.desear("ticks", [(m.proveedor, m.codigo) for m in self.aptos])
        self._rotar(int(inicio) // 60 * 60, None)
        self._encolar(self.etapa2, None)
        minuto = int(inicio) // 60 * 60
        self.esperar(minuto + 60 + RETRASO, historial=False)
        limite = inicio + plazo
        while self._pendientes and self._reloj() < limite:
            if not self._un_historial(limite):
                break
        corte = max(minuto + 120, (int(self._reloj()) // 60 + 1) * 60)
        return corte

    def _encolar(self, simbolos, posicion):
        orden = {s: n for n, s in enumerate(self.etapa2)}
        cola = (set(self._pendientes) | set(simbolos)) & set(self.etapa2)
        self._pendientes = sorted(cola, key=lambda s: (s != posicion, s not in PRIORITARIOS, orden[s]))

    def _rotar(self, corte, posicion):
        """Recalcula la etapa 2 y ajusta los libros. Devuelve si cambió."""
        fijos = [posicion] if posicion else []
        nueva = etapa_dos(self.mercados, self.aj.cupo_libros, corte, self.aj, self._movimientos, fijos)
        self._rotacion = corte // (self.aj.rotacion_min * 60)
        if nueva == self.etapa2:
            return False
        self.cliente.desear("books", [self.clave(s) for s in nueva])
        self.etapa2 = nueva
        self._encolar((), posicion)
        return True

    def _un_historial(self, limite):
        """Pide la ventana del primer pendiente si la cuota lo permite antes de `limite`."""
        if self.cliente._caido:
            return False               # sin conexión no se gasta cuota ni se descarta al instrumento
        espera = self.cliente.cuota.espera()
        if espera > 0:
            if self._reloj() + espera >= limite:
                return False
            self._dormir(espera)
        simbolo = self._pendientes[0]
        m = self._por_simbolo[simbolo]
        fin = int((self._reloj() - RETRASO) // 60) * 60     # solo minutos ya cerrados en la fuente
        try:
            self.cliente.historial(simbolo, m.proveedor, m.codigo, fin - self.aj.velas_requeridas * 60, fin)
            self.historiales += 1
            self._sin_historial.pop(simbolo, None)
        except CuotaAgotada:
            return False
        except (ValueError, TimeoutError) as error:
            if self.cliente._caido:
                return False
            intentos = self._sin_historial.get(simbolo, ("", 0, 0))[2] + 1
            self._sin_historial[simbolo] = (str(error)[:160], self._reloj(), intentos)
        self._pendientes.pop(0)
        return True

    def esperar(self, hasta, historial=True):
        """Espera hasta `hasta` atendiendo, dentro de la cuota, las ventanas que faltan."""
        while self._reloj() < hasta:
            if self.cliente.fatal:
                raise self.cliente.fatal
            if self.cliente._hilo is None:
                self.cliente.bombear()
            # Cerca del corte no se inicia un pedido: una respuesta lenta no debe demorarlo.
            if historial and self._pendientes and self._reloj() + 8 < hasta:
                if self._un_historial(hasta - 6):
                    continue
            self._dormir(min(self._paso, max(0.0, hasta - self._reloj())))

    def reparar(self, simbolo, desde, hasta, limite):
        """Recupera con histórico los minutos [desde, hasta) de un instrumento. Verificable."""
        m = self._por_simbolo[simbolo]
        while self._reloj() < limite:
            espera = self.cliente.cuota.espera()
            if espera > 0:
                if self._reloj() + espera >= limite:
                    return False
                self._dormir(espera)
            try:
                self.cliente.historial(simbolo, m.proveedor, m.codigo, desde, hasta)
                self.historiales += 1
                return True
            except CuotaAgotada:
                continue
            except (ValueError, TimeoutError):
                # Vela todavía sin cerrar en la fuente, respuesta lenta o conexión en recuperación.
                self._dormir(min(2.0, max(0.0, limite - self._reloj())))
        return False

    def instantanea(self, corte, posicion=None):
        """Observaciones del corte: datos recibidos a tiempo, sin esperar a un símbolo lento."""
        if self.cliente.fatal:
            raise self.cliente.fatal
        if self.cliente._hilo is None:
            self.cliente.bombear()
        self.cliente.reintentar_rechazos()
        crudo = self.cliente.almacen.instantanea(corte, [(m.proveedor, m.codigo) for m in self.aptos])
        en_dos = set(self.etapa2)
        perdidos = self.cliente.sin_cobertura()
        observaciones = {}
        for m in self.mercados:
            if not m.apto:
                observaciones[m.simbolo] = Observacion(m, (), None, 1)
                continue
            velas, libro, _ = crudo[(m.proveedor, m.codigo)]
            observaciones[m.simbolo] = Observacion(m, velas, libro if m.simbolo in en_dos else None,
                                                   2 if m.simbolo in en_dos else 1)
            n = self.aj.velas_movimiento
            if len(velas) > n and velas[-1][0] == corte - 60 and all(
                    b[0] - a[0] == 60 for a, b in zip(velas[-n - 1:-1], velas[-n:])):
                self._movimientos[m.simbolo] = movimiento(velas, n, self.aj.tope_rango_pb)
            else:
                self._movimientos.pop(m.simbolo, None)
        # Una ventana incompleta por un hueco reciente se repara por histórico en la espera.
        faltan = []
        for s in self.etapa2:
            velas = observaciones[s].velas
            n = self.aj.velas_requeridas
            completa = len(velas) >= n and velas[-1][0] == corte - 60 and all(
                b[0] - a[0] == 60 for a, b in zip(velas[-n:-1], velas[-n + 1:]))
            fallo = self._sin_historial.get(s)
            if completa:
                self._sin_historial.pop(s, None)
            elif fallo is None or self._reloj() - fallo[1] >= (
                    REINTENTO_CORTO_S if fallo[2] <= 2 else REINTENTO_LARGO_S):
                faltan.append(s)
        self._encolar(faltan, posicion)
        if corte // (self.aj.rotacion_min * 60) != self._rotacion:
            self._rotar(corte, posicion)
        self.sin_cobertura = {s: motivo for s, motivo in
                              ((m.simbolo, perdidos.get((m.proveedor, m.codigo))) for m in self.aptos) if motivo}
        return observaciones

    def estado(self):
        """Cuántos instrumentos hay en cada etapa y qué quedó fuera de cobertura."""
        return {"publicados": len(self.mercados), "aptos_catalogo": len(self.aptos),
                "etapa1": len(self.aptos) - len(self.etapa2), "etapa2": len(self.etapa2),
                "cupo_libros": self.aj.cupo_libros, "historiales": self.historiales,
                "historial_pendiente": len(self._pendientes),
                "sin_historial": {s: v[0] for s, v in sorted(self._sin_historial.items())},
                "sin_cobertura": dict(sorted(self.sin_cobertura.items())),
                "reconexiones": self.cliente.reconexiones,
                "ticks": self.cliente.almacen.ticks, "libros": self.cliente.almacen.libros,
                "ticks_tardios": self.cliente.almacen.tardios,
                "ticks_de_minutos_parciales": self.cliente.almacen.omitidos,
                "eventos_invalidos": self.cliente.almacen.invalidos}
