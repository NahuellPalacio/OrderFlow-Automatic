"""Proveedor de mercado simulado. Sin red, sin credenciales y sin consumo del plan.

Imita el canal de datos documentado (sub, sub_ok, events, snapshot_end, req, res, err)
con precios, libros y demoras inventados y reproducibles. Sirve a las pruebas, a la
demostración del panel y a la medición de tiempos. Nada de lo que produce es un dato
de mercado real.
"""
from decimal import Decimal as D
import heapq
import json
import os
import random
import unittest

# El diagnóstico de arranque de INICIAR.cmd omite las pruebas largas. La suite completa las corre.
LENTA = unittest.skipIf(os.environ.get("ASCENT_DIAGNOSTICO") == "1",
                        "Prueba larga del escáner: se corre con python -m unittest")

PASO = 15                 # segundos entre marcas simuladas de cada instrumento
NIVELES = 5
BASES = {"NAS100": "27900", "SP500": "7395", "BTC": "48600", "ETH": "1568", "SOL": "60.5",
         "XRP": "0.7941", "BNB": "464.7", "XAU": "3649.5", "NVDA": "140.28", "EUR": "1.0842",
         "JPY": "151.32"}


class Fin(Exception):
    """Corta una corrida simulada cuando una prueba ya vio lo que necesitaba."""


class Reloj:
    """Reloj de pared y monotónico a la vez, que solo avanza cuando alguien espera."""

    def __init__(self, inicio):
        self.seg = float(inicio)

    def ahora(self):
        return self.seg

    def avanzar(self, segundos):
        self.seg += max(0.0, segundos)


def catalogo_simulado(n=8, otras_clases=False):
    """Lista con la forma de `GET /v1/markets`. Los identificadores extra son de prueba."""
    fijos = [("composite", "XYZ100", "XYZ100"), ("hyperliquid", "xyz:SP500", "SP500"),
             ("binance", "BTCUSDT", "BTC"), ("binance", "ETHUSDT", "ETH"), ("binance", "SOLUSDT", "SOL"),
             ("binance", "XRPUSDT", "XRP"), ("binance", "BNBUSDT", "BNB")]
    filas = fijos[:n] + [("binance", f"SIM{i:03d}USDT", f"SIM{i:03d}") for i in range(1, n - 6)]
    if otras_clases:
        filas += [("binance", "XAUUSDT", "XAU"), ("binance", "NVDAUSDT", "NVDA"),
                  ("veranta", "EURUSD", "EUR"), ("veranta", "USDJPY", "JPY")]
    # Igual que el catálogo real leído el 24/12/2026: solo los doce campos obligatorios.
    return [dict(market_id=f"{p}|{c}", provider=p, symbol=s, coin=c, size_decimals=3, max_leverage=10,
                 tick_size=0.00000001, size_step=0.001, min_size=0.001, min_notional=10,
                 default_venue=True, contract_size=1) for p, c, s in filas]


def clases_simuladas(crudos):
    """Clases de los instrumentos inventados. Oro y acción quedan con clase pero sin habilitar."""
    clases = {c["market_id"]: "cripto" for c in crudos if c["symbol"].startswith("SIM")}
    clases.update({"binance|XAUUSDT": "materia_prima", "binance|NVDAUSDT": "accion"})
    return clases


class Mercado:
    """Trayectorias inventadas. `fallas` describe incidentes por símbolo visible.

    Claves de falla, en segundos relativos al inicio: `cerrado` [(desde, hasta)],
    `libro_viejo` desde, `huecos` y `huecos_reparables` [minutos sin marcas], `demora`,
    `libro_fino` bool, `sin_historial` bool, `spread_pb`, `volatilidad_pb`, `quieto` desde, `profundidad`
    y `saltos` {minuto: cambio en pb}.
    """

    def __init__(self, crudos, inicio, semilla=7, fallas=None, red_ms=(60, 250)):
        self.inicio = int(inicio) // 60 * 60
        self.base = self.inicio - 2 * 3600
        self.fallas = fallas or {}
        self.red_ms = red_ms
        self.semilla = semilla
        # Nombre local: el Nasdaq se publica como XYZ100 y el proyecto lo llama NAS100.
        nombre = lambda c: "NAS100" if c["market_id"] == "composite|XYZ100" else c["symbol"]
        self.por_clave = {(c["provider"], c["coin"]): nombre(c) for c in crudos}
        self._precios = {}
        self._azar = {}
        self._formas = {}
        self._paso = {}
        for n, c in enumerate(crudos):
            s = nombre(c)
            self._azar[s] = random.Random(semilla * 1000 + n)
            self._precios[s] = [D(BASES.get(s, str(20 + 3 * n)))]
            base = self._precios[s][0]
            self._paso[s] = D("0.01") if base >= 1000 else D("0.001") if base >= 10 else D("0.00001")

    def _falla(self, simbolo, clave, defecto=None):
        return self.fallas.get(simbolo, {}).get(clave, defecto)

    def precio(self, simbolo, k):
        """Marca en el paso k desde la base. Camino aleatorio con semilla fija."""
        serie, azar = self._precios[simbolo], self._azar[simbolo]
        vol = self._falla(simbolo, "volatilidad_pb", 2.0 + (sum(map(ord, simbolo)) % 7))
        saltos = self._falla(simbolo, "saltos", {})
        quieto = self._falla(simbolo, "quieto")
        while len(serie) <= k:
            rel = self.base + len(serie) * PASO - self.inicio
            amplitud = vol if quieto is None or rel < quieto else 0.02
            cambio = D(str(round(azar.uniform(-amplitud, amplitud), 4))) / 10000
            if rel % 60 == 0 and rel // 60 in saltos:
                cambio += D(str(saltos[rel // 60])) / 10000
            serie.append((serie[-1] * (1 + cambio)).quantize(self._paso[simbolo]))
        return serie[k]

    def activo(self, simbolo, t, historial=False):
        """Si hay marcas en ese instante. Los `huecos_reparables` sí figuran en el histórico."""
        rel = t - self.inicio
        if any(a <= rel < b for a, b in self._falla(simbolo, "cerrado", ())):
            return False
        minuto = (int(t) // 60 * 60 - self.inicio) // 60
        if minuto in self._falla(simbolo, "huecos", ()):
            return False
        return historial or minuto not in self._falla(simbolo, "huecos_reparables", ())

    def demora(self, simbolo, k):
        """Demora de red de un evento, en segundos. Misma entrada, misma demora."""
        azar = random.Random(f"{self.semilla}:{simbolo}:{k}")
        mediana, p95 = self.red_ms
        ms = mediana if azar.random() < 0.5 else mediana + (p95 - mediana) * azar.random() ** 0.5
        return ms / 1000 + self._falla(simbolo, "demora", 0.0)

    def vela(self, simbolo, minuto):
        """Vela de marca del minuto, armada con las mismas marcas que salen por el canal."""
        k0 = (minuto - self.base) // PASO
        if minuto + 60 > self.inicio and not self.activo(simbolo, minuto, historial=True):
            return None
        px = [self.precio(simbolo, k0 + i) for i in range(60 // PASO)]
        return px[0], max(px), min(px), px[-1]

    def libro(self, simbolo, k):
        medio = self.precio(simbolo, k)
        forma = self._formas.get(simbolo)
        if forma is None:
            spread = D(str(self._falla(simbolo, "spread_pb", 1.0 + (len(simbolo) % 3)))) / 10000
            fondo = D(str(self._falla(simbolo, "profundidad", 40000 + 9000 * (sum(map(ord, simbolo)) % 9))))
            if self._falla(simbolo, "libro_fino"):
                fondo = D("60")
            pasos = [spread / 2 + D(i) * D("0.00015") for i in range(NIVELES)]
            forma = self._formas[simbolo] = (fondo, [1 - x for x in pasos], [1 + x for x in pasos])
        fondo, abajo, arriba = forma
        cantidad = str((fondo / medio).quantize(D("0.000001")))
        paso = self._paso[simbolo] / 10
        bids = [{"px": str((medio * f).quantize(paso)), "sz": cantidad, "n": None} for f in abajo]
        asks = [{"px": str((medio * f).quantize(paso)), "sz": cantidad, "n": None} for f in arriba]
        return bids, asks


class Servidor:
    """Fábrica de conexiones simuladas sobre un mismo mercado. Aplica cuotas como el real."""

    def __init__(self, mercado, reloj, caidas=(), cuota_historial=30):
        self.mercado, self.reloj = mercado, reloj
        self.caidas = [(mercado.inicio + a, mercado.inicio + b) for a, b in caidas]
        self.cuota_historial = cuota_historial
        self.historiales = []          # hora de cada pedido aceptado
        self.rechazos_cuota = 0
        self.conexiones = 0
        self.pings = 0
        self.max_libros = 0
        self.subs_grandes = 0

    def caido(self):
        return any(a <= self.reloj.ahora() < b for a, b in self.caidas)

    def abrir(self):
        if self.caido():
            raise ConnectionError("servidor simulado fuera de línea")
        self.conexiones += 1
        return Conexion(self)


class Conexion:
    """Objeto con `send`, `recv` y `close`, como el socket del cliente real."""

    def __init__(self, servidor):
        self.s = servidor
        self.m = servidor.mercado
        self.subs = {}          # id -> dict(canal, claves, desde_k)
        self.cola = []          # (llegada, orden, cuadro)
        self.orden = 0
        self.cerrada = False

    def _poner(self, llegada, cuadro):
        self.orden += 1
        heapq.heappush(self.cola, (llegada, self.orden, cuadro))

    def send(self, texto):
        if self.cerrada or self.s.caido():
            raise ConnectionError("conexión simulada cerrada")
        c = json.loads(texto)
        ahora = self.s.reloj.ahora()
        red = 0.05
        if c["op"] == "sub":
            claves = [(p, sym) for p in c["payload"].get("providers", []) for sym in c["payload"]["symbols"]]
            if len(c["payload"]["symbols"]) > 32:
                self.s.subs_grandes += 1
                self._poner(ahora + red, {"op": "sub_err", "id": c["id"], "error": {"reason": "invalid filter"}})
                return
            k = int((ahora - self.m.base) // PASO)
            self.subs[c["id"]] = dict(canal=c["channel"], claves=claves, k=k, token=f"s{id(self)}-{c['id']}")
            libros = {cl for s in self.subs.values() if s["canal"] == "books" for cl in s["claves"]}
            self.s.max_libros = max(self.s.max_libros, len(libros))
            if len(libros) > 64:
                del self.subs[c["id"]]
                self._poner(ahora + red, {"op": "sub_err", "id": c["id"],
                                          "error": {"reason": "lease limit exceeded on one connection"}})
                return
            self._poner(ahora + red, {"op": "sub_ok", "id": c["id"], "sub": self.subs[c["id"]]["token"],
                                      "snapshotBoundary": True})
            if c["channel"] == "books":
                eventos = [e for cl in claves for e in [self._libro(cl, k)] if e]
                if eventos:
                    self._poner(ahora + red, {"op": "events", "sub": self.subs[c["id"]]["token"], "events": eventos})
            self._poner(ahora + red, {"op": "snapshot_end", "id": c["id"]})
        elif c["op"] == "unsub":
            self.subs.pop(c["id"], None)
        elif c["op"] == "req" and c["method"] == "ping":
            self.s.pings += 1
            self._poner(ahora + red, {"op": "res", "id": c["id"], "result": int(ahora * 1000)})
        elif c["op"] == "req" and c["method"] == "candles.history":
            self._historial(c, ahora)

    def _historial(self, c, ahora):
        recientes = [t for t in self.s.historiales if t > ahora - 60]
        if len(recientes) >= self.s.cuota_historial:
            self.s.rechazos_cuota += 1
            espera = int((recientes[0] + 60 - ahora) * 1000) + 1
            self._poner(ahora + 0.05, {"op": "err", "id": c["id"],
                                       "error": {"name": "RequestFailed", "retryAfterMs": espera}})
            return
        self.s.historiales.append(ahora)
        x = c["payload"]
        simbolo = self.m.por_clave.get((x["provider"], x["symbol"]))
        velas = []
        if simbolo and not self.m._falla(simbolo, "sin_historial"):
            for ms in range(x["startTime"], x["endTime"], 60000):
                t = ms // 1000
                v = self.m.vela(simbolo, t)
                if v is None:
                    continue
                velas.append(dict(provider=x["provider"], symbol=x["symbol"], interval="1m", openTime=ms,
                                  closeTime=ms + 59999, open=str(v[0]), high=str(v[1]), low=str(v[2]),
                                  close=str(v[3]), volume="0", isFinal=t + 60 + 5 <= ahora, priceKind="mark"))
        self._poner(ahora + self.m.demora(simbolo or "?", len(self.s.historiales)),
                    {"op": "res", "id": c["id"], "result": velas})

    def _libro(self, clave, k):
        simbolo = self.m.por_clave.get(clave)
        t = self.m.base + k * PASO
        viejo = self.m._falla(simbolo, "libro_viejo")
        if simbolo is None or not self.m.activo(simbolo, t) or (viejo is not None and t - self.m.inicio >= viejo):
            return None
        bids, asks = self.m.libro(simbolo, k)
        return dict(provider=clave[0], symbol=clave[1], time=t * 1000, bids=bids, asks=asks,
                    receivedAt="simulado")

    def _generar(self, ahora):
        k_ahora = int((ahora - self.m.base) // PASO)
        for sub in self.subs.values():
            while sub["k"] < k_ahora:
                sub["k"] += 1
                k = sub["k"]
                t = self.m.base + k * PASO
                por_llegada = {}
                for clave in sub["claves"]:
                    simbolo = self.m.por_clave.get(clave)
                    if simbolo is None:
                        continue
                    llegada = round(t + self.m.demora(simbolo, k), 2)
                    if sub["canal"] == "books":
                        e = self._libro(clave, k)
                        if e:
                            por_llegada.setdefault(llegada, []).append(e)
                    elif sub["canal"] == "ticks" and self.m.activo(simbolo, t):
                        px = self.m.precio(simbolo, k)
                        base = dict(provider=clave[0], symbol=clave[1], time=t * 1000 + 400, receivedAt="simulado")
                        # Los tres tipos de precio llegan mezclados: solo `mark` arma las velas.
                        por_llegada.setdefault(llegada, []).extend([
                            dict(base, kind="last", price=str(px * D("1.0009"))),
                            dict(base, kind="mark", price=str(px)),
                            dict(base, kind="mid", price=str(px * D("0.9993")))])
                for llegada, eventos in por_llegada.items():
                    self._poner(llegada, {"op": "events", "sub": sub["token"], "events": eventos})

    def recv(self, timeout=None):
        if self.cerrada or self.s.caido():
            raise ConnectionError("conexión simulada cerrada")
        ahora = self.s.reloj.ahora()
        self._generar(ahora)
        if self.cola and self.cola[0][0] <= ahora:
            return json.dumps(heapq.heappop(self.cola)[2])
        raise TimeoutError

    def close(self):
        self.cerrada = True


class Guion:
    """Modelo falso. `pasos` es una lista de (función o propuesta, segundos de demora)."""

    def __init__(self, pasos, reloj, maximo=None, nombre="demo-guion"):
        self.pasos, self.reloj, self.modelo = list(pasos), reloj, nombre
        self.maximo = maximo or len(self.pasos)
        self.usadas = 0
        self.contextos = []
        self.inicios = []       # hora en que empezó cada consulta

    def __call__(self, contexto):
        paso, demora = self.pasos[min(self.usadas, len(self.pasos) - 1)]
        self.usadas += 1
        self.contextos.append(contexto)
        self.inicios.append(self.reloj.ahora())
        demora = demora(self.usadas) if callable(demora) else demora
        self.reloj.avanzar(demora)
        return paso(contexto) if callable(paso) else paso


class Montaje:
    """Todo el camino real del escáner sobre el proveedor simulado, sin hilos ni red."""

    def __init__(self, n=8, inicio=1798200012, fallas=None, caidas=(), ajustes=None, otras_clases=False,
                 red_ms=(60, 250), semilla=7, crudos=None):
        import catalogo
        import escaner
        import flujo
        self.reloj = Reloj(inicio)
        self.crudos = crudos if crudos is not None else catalogo_simulado(n, otras_clases)
        self.ajustes = ajustes or escaner.Ajustes(clases_por_mercado=clases_simuladas(self.crudos))
        self.mercados, self.descartes = catalogo.normalizar(
            self.crudos, self.ajustes.clases, self.ajustes.friccion_pb, self.ajustes.clases_por_mercado)
        catalogo.registrar_en_motor(self.mercados)
        self.mercado = Mercado(self.crudos, inicio, semilla, fallas, red_ms)
        self.servidor = Servidor(self.mercado, self.reloj, caidas)
        self.almacen = flujo.Almacen()
        self.cuota = flujo.Cuota(self.ajustes.historial_por_minuto, monotono=self.reloj.ahora)
        self.cliente = flujo.ClienteFlujo(self.servidor.abrir, self.almacen, self.cuota, self.reloj.ahora,
                                          self.reloj.avanzar, azar=lambda: 0.0)
        self.cliente.conectar()
        self.fuente = flujo.Fuente(self.cliente, self.mercados, self.ajustes, self.reloj.ahora,
                                   self.reloj.avanzar, paso=5.0)
        self.eventos = []

    def correr(self, modelo, ciclos=6, sesion="simulada", hasta=None):
        """Ejecuta el piloto con escáner. Los eventos quedan en `self.eventos`.

        `hasta(eventos)` permite cortar antes: devuelve None en lugar del resumen.
        """
        import piloto_escaner

        def registro(evento):
            self.eventos.append(evento)
            if hasta is not None and hasta(self.eventos):
                raise Fin
        try:
            return piloto_escaner.observar(self.fuente, modelo, registro, ciclos, self.reloj.ahora,
                                           self.reloj.ahora, sesion=sesion,
                                           origen_catalogo={"origen": "simulado"}, avisar=lambda *_: None)
        except Fin:
            return None

    def de(self, tipo):
        return [e for e in self.eventos if e["tipo"] == tipo]
