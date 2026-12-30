"""Genera los diarios ficticios del modo demostración y de las pruebas del panel.

Usa el motor y el piloto reales con un reloj, un canal de precios y un modelo
falsos, igual que la suite del proyecto. No abre conexiones, no consulta a Codex
y no escribe en `resultados`. Los precios y las decisiones son inventados.

    python -B panel/herramientas/generar_escenarios.py
"""
from __future__ import annotations

from contextlib import redirect_stdout
from decimal import Decimal as D
from io import StringIO
import json
from pathlib import Path
import random
import sys
from unittest.mock import patch

PANEL = Path(__file__).resolve().parent.parent
RAIZ = PANEL.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(RAIZ))

import agente                                   # noqa: E402
from ascent import simular                      # noqa: E402
import instrumentos                             # noqa: E402
from instrumentos import ficha                  # noqa: E402
import simulacion                               # noqa: E402
from motor import Vela, leer_fecha              # noqa: E402
import piloto                                   # noqa: E402

DEMO = PANEL / "demo"
PRUEBAS = PANEL / "web" / "src" / "pruebas" / "escenarios"
MERCADOS = ("NAS100", "BTCUSDT", "ETHUSDT")
BASES = {"NAS100": (D("27890.00"), 2), "BTCUSDT": (D("48450.0"), 1), "ETHUSDT": (D("1565.00"), 2)}
CASO_REAL = [
    {"tipo": "COMIENZO", "utc": "2026-12-24T12:46:00Z", "modelo": "auto",
     "mercados": ["NAS100", "BTCUSDT", "ETHUSDT"], "consultas_maximas": 1,
     "objetivo_nivel": 4, "solo_simulacion": True},
    {"tipo": "DECISION", "utc": "2026-12-24T12:46:00Z", "recibida": "2026-12-24T12:46:50Z",
     "nivel": 1, "equity": "5000",
     "decision": {"accion": "SHORT", "mercado": "NAS100", "stop_pb": 9, "objetivo_pb": 20,
                  "fundamento": "NAS100 muestra máximos y mínimos descendentes y cierra en el "
                                "mínimo de la ventana, 27882,45. Su costo de ida y vuelta es de "
                                "2 pb frente a 10 pb en las criptos. Una recuperación sobre "
                                "27906,35 invalidaría la tesis bajista."},
     "solo_lectura": True},
    {"tipo": "RESUMEN", "estado": "IA_VERIFICADA", "nivel": 1, "premio_simulado_usd": "0.00",
     "equity_usd": "5000.00", "posicion_abierta": False, "menor_distancia_al_piso_usd": "250.00",
     "operaciones_cerradas": 0, "vetos": 0, "minutos_ambiguos": 0,
     "costos_usd": {"comision": "0.00", "swap": "0.00", "friccion": "0.00"}, "consultas": 1},
]


class Precios:
    """Velas inventadas y reproducibles. `tramos` fija la deriva en pb por minuto."""

    def __init__(self, inicio, tramos=None, semilla=7, saltos=None):
        self.inicio = inicio
        self.velas = {}
        tramos = tramos or {}
        saltos = saltos or {}
        for n, mercado in enumerate(MERCADOS):
            base, decimales = BASES[mercado]
            paso = D(1).scaleb(-decimales)
            azar = random.Random(semilla * 100 + n)
            previo = base
            serie = {}
            for k in range(-45, 130):
                deriva = None
                for (desde, hasta), pb in tramos.get(mercado, {}).items():
                    if desde <= k <= hasta:
                        deriva = pb
                ruido = azar.uniform(-2.2, 2.2) if deriva is None else azar.uniform(-0.25, 0.25)
                mecha_alta, mecha_baja = azar.uniform(0.1, 1.2), azar.uniform(0.1, 1.2)
                if deriva is not None:
                    mecha_alta, mecha_baja = mecha_alta / 3, mecha_baja / 3
                cambio = D(str(round((deriva or 0) + ruido, 3))) / 10000
                cambio += D(str(saltos.get(mercado, {}).get(k, 0))) / 100
                o = previo
                c = (o * (1 + cambio)).quantize(paso)
                h = (max(o, c) * (1 + D(str(round(mecha_alta, 3))) / 10000)).quantize(paso)
                l = (min(o, c) * (1 - D(str(round(mecha_baja, 3))) / 10000)).quantize(paso)
                serie[inicio + k * 60] = Vela(o, max(h, o, c), min(l, o, c), c)
                previo = c
            self.velas[mercado] = serie


class Reloj:
    def __init__(self, inicio, corte=None):
        self.seg = inicio + 12
        self.corte = corte

    def ahora(self):
        return self.seg

    def avanzar(self, s):
        self.seg += s
        if self.corte is not None and self.seg >= self.corte:
            raise KeyboardInterrupt


class Canal:
    """Responde `ping` y `candles.history` como el proveedor, sin red."""

    def __init__(self, reloj, precios):
        self.reloj, self.precios, self.pedido = reloj, precios, None

    def send(self, texto):
        self.pedido = json.loads(texto)

    def recv(self, timeout):
        q = self.pedido
        if q["method"] == "ping":
            return json.dumps(dict(op="res", id=q["id"], result=int(self.reloj.ahora() * 1000)))
        x = q["payload"]
        mercado = next(m for m in MERCADOS if ficha(m).simbolo == x["symbol"])
        velas = []
        for ms in range(x["startTime"], x["endTime"], 60000):
            v = self.precios.velas[mercado][ms // 1000]
            velas.append(dict(provider=x["provider"], symbol=x["symbol"], openTime=ms, interval="1m",
                              open=str(v.o), high=str(v.h), low=str(v.l), close=str(v.c), isFinal=True))
        return json.dumps(dict(op="res", id=q["id"], result=velas))


class Guion:
    """Modelo falso. Cada paso es (propuesta, segundos de demora)."""

    def __init__(self, pasos, reloj, nombre="demo-guion"):
        self.pasos, self.reloj, self.modelo = pasos, reloj, nombre
        self.maximo, self.usadas = len(pasos), 0

    def __call__(self, contexto):
        propuesta, demora = self.pasos[self.usadas]
        self.usadas += 1
        self.reloj.avanzar(demora)
        return propuesta


def piloto_ficticio(inicio, pasos, precios, corte=None, ciclos=6, nombre="demo-guion"):
    reloj = Reloj(inicio, corte)
    modelo = Guion(pasos, reloj, nombre)
    modelo.maximo = ciclos
    eventos = []
    try:
        with patch("datos.time.sleep", side_effect=reloj.avanzar), redirect_stdout(StringIO()):
            piloto.observar(Canal(reloj, precios), modelo, eventos.append, ciclos,
                            reloj.ahora, reloj.avanzar, MERCADOS)
    except KeyboardInterrupt as exc:
        # Misma forma que escribe iniciar.conectar al interrumpirse una sesión.
        eventos.append(dict(tipo="INTERRUMPIDO", clase=type(exc).__name__,
                            consultas_iniciadas=modelo.usadas))
    return eventos


def completo():
    """Entrada con objetivo, espera, descarte tardío, veto, swap y cierre pedido."""
    inicio = leer_fecha("2026-11-03T13:50:00Z")
    precios = Precios(inicio, {"NAS100": {(1, 9): 4.2, (61, 78): -1.4}})
    p = agente.propuesta
    pasos = [
        (p("LONG", "NAS100", 12, 25, "Dato ficticio. NAS100 encadena cierres ascendentes y su costo "
           "de ida y vuelta es el menor del grupo. Un cierre bajo el mínimo previo invalida la idea."), 21),
        (p(motivo="Dato ficticio. Los tres mercados laterales y sin rango suficiente para cubrir "
           "costos. Una ruptura con cierre fuera del rango cambiaría la lectura."), 26),
        (p("SHORT", "BTCUSDT", 30, 60, "Dato ficticio. BTCUSDT rechaza el máximo de la ventana. "
           "Un cierre por encima de ese máximo invalida la idea."), 47),
        (p("SHORT", "ETHUSDT", 15, 8, "Dato ficticio. ETHUSDT pierde impulso tras tres máximos "
           "decrecientes. Un cierre sobre el último máximo invalida la idea."), 24),
        (p("SHORT", "NAS100", 15, 40, "Dato ficticio. NAS100 marca mínimos descendentes y cierra "
           "cerca del mínimo. Una recuperación sobre la última apertura invalida la idea."), 30),
        (p("CERRAR", motivo="Dato ficticio. El descenso perdió ritmo cerca del objetivo y el cargo "
           "horario ya se aplicó. Se propone cerrar la posición."), 19),
    ]
    return piloto_ficticio(inicio, pasos, precios)


def interrumpido():
    """Sesión detenida con Ctrl+C: queda una posición simulada sin cierre ni resumen."""
    inicio = leer_fecha("2026-11-04T18:20:00Z")
    precios = Precios(inicio, {"BTCUSDT": {(16, 30): 1.1}}, semilla=11)
    p = agente.propuesta
    pasos = [
        (p(motivo="Dato ficticio. Sin dirección clara en la ventana. Un cierre fuera del rango "
           "cambiaría la lectura."), 28),
        (p("LONG", "BTCUSDT", 35, 70, "Dato ficticio. BTCUSDT supera el máximo de la ventana con "
           "cierres crecientes. Un cierre bajo la apertura de ruptura invalida la idea."), 33),
    ] + [(p(), 20)] * 4
    return piloto_ficticio(inicio, pasos, precios, corte=inicio + 22 * 60 + 40)


def nivel_piloto():
    """Un salto inventado supera la meta del nivel 1 y la cuenta se reinicia en el nivel 2."""
    inicio = leer_fecha("2026-11-05T10:05:00Z")
    precios = Precios(inicio, {"NAS100": {(1, 2): 0.5}}, semilla=13, saltos={"NAS100": {3: 14}})
    p = agente.propuesta
    pasos = [
        (p("LONG", "NAS100", 50, 2000, "Dato ficticio. Entrada de prueba para forzar la meta."), 20),
    ] + [(p(motivo="Dato ficticio. Abstención tras el reinicio de nivel."), 22)] * 5
    return piloto_ficticio(inicio, pasos, precios)


def replay_niveles():
    """Replay sin velas en el diario. Cuatro niveles con reinicio y cobro simulado."""
    inicio = leer_fecha("2026-10-20T09:00:00Z")
    datos, previo = {}, [D("100"), D("40")]
    for i in range(420):
        velas = {}
        for j, s in enumerate(("DEMOAUSDT", "DEMOBUSDT")):
            o = previo[j]
            c = (o * (D("1.0045") if j == 0 else D("0.9995"))).quantize(D("0.0001"))
            velas[s] = Vela(o, max(o, c), min(o, c), c)
            previo[j] = c
        datos[inicio + i * 60] = velas
    estado = {"n": 0}

    def decisor(c):
        estado["n"] += 1
        if c["cuenta"]["posicion"]:
            return agente.propuesta(motivo="Dato ficticio. Se mantiene la posición.")
        if estado["n"] == 4:
            return agente.propuesta("SHORT", "DEMOAUSDT", 20, 400,
                                    "Dato ficticio. Entrada contraria de prueba.")
        if estado["n"] == 9:
            return agente.propuesta(motivo="Dato ficticio. Abstención de prueba.")
        return agente.propuesta("LONG", "DEMOAUSDT", 20, 5000,
                                "Dato ficticio. Tendencia inventada para recorrer los niveles.")

    m = simular(datos, decisor, cada=15, hasta=4)
    opciones = dict(cada=15, hasta=4, offset=0, friccion_pb=None)
    return [dict(tipo="CONFIG", modo="DEMO FICTICIA", opciones=opciones), *m.eventos,
            dict(tipo="RESUMEN", modo="DEMO FICTICIA", **m.resumen())]


def _escaner(pasos, ciclos, sesion, **montaje):
    """Piloto con escáner sobre el proveedor simulado. Mismo camino que una sesión real."""
    try:
        mo = simulacion.Montaje(inicio=leer_fecha("2026-11-06T15:28:12Z"), **montaje)
        mo.correr(simulacion.Guion(pasos, mo.reloj, maximo=ciclos), ciclos, sesion=sesion)
        return mo.eventos
    finally:
        instrumentos.REGISTRO.clear()


def escaner_piloto():
    """Ranking por minuto y seis ciclos: entrada, mantener, cierre, espera, veto y descarte."""
    p = agente.propuesta
    con = lambda ctx: ctx["cuenta"]["posicion"] is not None

    def primera(ctx):
        lista = list(ctx["mercados"])
        return p("LONG", "NAS100" if "NAS100" in lista else lista[0], 60, 120, "Dato ficticio. NAS100 tiene "
                 "el menor costo de la lista y cierres ascendentes. Un cierre bajo el mínimo previo invalida la idea.")

    def mantener(ctx):
        return p(motivo="Dato ficticio. La posición sigue dentro del rango esperado y no hay señal de salida. "
                        "Un cierre contra la tendencia cambiaría la lectura." if con(ctx) else
                        "Dato ficticio. Ningún candidato muestra dirección clara.")

    def cerrar(ctx):
        return p("CERRAR", motivo="Dato ficticio. El avance perdió ritmo cerca del objetivo. Se propone "
                                  "cerrar la posición.") if con(ctx) else mantener(ctx)

    def esperar(ctx):
        return p(motivo="Dato ficticio. Los cinco candidatos están laterales y el costo de ida y vuelta "
                        "supera el movimiento reciente. Una ruptura con cierre fuera del rango cambiaría la lectura.")

    def corto(ctx):
        lista = list(ctx["mercados"])
        return p("SHORT", "SOL" if "SOL" in lista else lista[0], 30, 60, "Dato ficticio. SOL marca máximos "
                 "decrecientes con buena profundidad. Un cierre sobre el último máximo invalida la idea.")
    fallas = {
        "SOL": {"volatilidad_pb": 9, "profundidad": 150000, "cerrado": [(3725, 3960)]},
        "BNB": {"libro_viejo": 1500},
        "SIM001": {"cerrado": [(2400, 10 ** 6)]},
        "SIM002": {"libro_fino": True},
        "ETH": {"huecos_reparables": [20]},
    }
    pasos = [(primera, 31), (mantener, 27), (cerrar, 24), (esperar, 29), (corto, 33), (primera, 58)]
    return _escaner(pasos, 6, "demo-escaner", n=9, otras_clases=True, fallas=fallas)


def escaner_solo_lectura():
    """Una consulta de verificación sobre los cinco mejores. La propuesta no se aplica."""
    p = agente.propuesta
    elegir = lambda ctx: p("SHORT", list(ctx["mercados"])[1], 20, 40, "Dato ficticio. El segundo de la lista "
                           "pierde impulso con costo bajo. Un cierre sobre el último máximo invalida la idea.")
    return _escaner([(elegir, 34)], 1, "demo-escaner-verificacion", n=8)


def escaner_sin_candidatos():
    """Ningún mercado tiene profundidad para el nocional de referencia: el escáner se abstiene."""
    finos = {s: {"libro_fino": True} for s in ("NAS100", "SP500", "BTC", "ETH", "SOL", "XRP", "BNB", "SIM001")}
    return _escaner([(agente.propuesta(), 20)], 1, "demo-escaner-abstencion", n=8, fallas=finos)


def escenarios():
    return {
        "caso-real": CASO_REAL,
        "piloto-completo": completo(),
        "piloto-interrumpido": interrumpido(),
        "piloto-nivel": nivel_piloto(),
        "replay-niveles": replay_niveles(),
        "escaner-piloto": escaner_piloto(),
        "escaner-solo-lectura": escaner_solo_lectura(),
        "escaner-sin-candidatos": escaner_sin_candidatos(),
    }


def texto(eventos):
    return "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in eventos)


def main():
    todos = escenarios()
    PRUEBAS.mkdir(parents=True, exist_ok=True)
    for nombre, eventos in todos.items():
        (PRUEBAS / f"{nombre}.jsonl").write_text(texto(eventos), encoding="utf-8", newline="\n")
    for nombre in ("piloto-completo", "piloto-interrumpido"):
        carpeta = DEMO / f"demo-{nombre}"
        carpeta.mkdir(parents=True, exist_ok=True)
        (carpeta / "diario.jsonl").write_text(texto(todos[nombre]), encoding="utf-8", newline="\n")
    (DEMO / "demo-replay-niveles.jsonl").write_text(texto(todos["replay-niveles"]),
                                                    encoding="utf-8", newline="\n")
    carpeta = DEMO / "demo-escaner"
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / "diario.jsonl").write_text(texto(todos["escaner-piloto"]), encoding="utf-8", newline="\n")
    for nombre, eventos in todos.items():
        tipos = {}
        for e in eventos:
            tipos[e["tipo"]] = tipos.get(e["tipo"], 0) + 1
        print(f"{nombre:22} {len(eventos):4} líneas  {tipos}")


if __name__ == "__main__":
    main()
