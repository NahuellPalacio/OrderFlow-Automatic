"""Ranking del escáner automático. Versión de fórmula: escaner-2.

Ordena mercados por condiciones de ejecución y por movimiento reciente. El puntaje no es
una probabilidad de éxito ni una señal de dirección: Codex conserva el criterio de entrada.

Fórmula, sobre los mercados aptos de un mismo corte:

- Movimiento, 35 %. Mediana del rango verdadero de las últimas 15 velas de un minuto, en
  puntos básicos sobre el cierre anterior. Cada rango se recorta a `tope_rango_pb`.
- Liquidez, 35 %. Profundidad en USD del lado más débil del libro dentro de una banda de
  `banda_pb` alrededor del punto medio. Conversión: precio por cantidad, válida solo para
  instrumentos que cotizan en USD.
- Costo, 30 %. Costo total estimado de ida y vuelta para `nocional_usd`: dos comisiones,
  costo de cruzar el libro en ambos sentidos y swap de `horizonte_swap_h` horas. El cruce
  ya contiene el spread y el deslizamiento, que no se suman otra vez.

Cada componente se pasa a percentil 0-100 con rango medio en los empates, el del costo se
invierte, y el puntaje es la suma ponderada. Con un solo apto, o si todos empatan, el
percentil es 50. Se ordena por puntaje exacto, luego menor costo, luego identificador.
"""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field, fields, replace
from decimal import Decimal as D
from fractions import Fraction
import json
from pathlib import Path

from catalogo import CLASES_HABILITADAS, COSTOS_OFICIALES, FRICCION_PB
from motor import fecha

VERSION = "escaner-2"
PB = D(10000)
# Columnas de cada fila del evento RANKING. Se escriben una sola vez, en el evento ESCANER.
# La comisión y el swap no se repiten por minuto: salen de la ficha del instrumento.
COLUMNAS = ("simbolo", "estado", "motivo", "etapa", "puesto", "puntaje", "p_mov", "p_liq", "p_costo",
            "mov_pb", "prof_usd", "spread_pb", "costo_pb", "cruce_pb", "marca", "edad_libro_s")
MOTIVOS = {
    "apto": "apto para el ranking",
    "catalogo": "excluido por el catálogo",
    "sin_datos": "fuente sin cobertura: no llegaron marcas",
    "sin_marcas_recientes": "sin marcas en el último minuto: mercado cerrado o fuente detenida",
    "historial_incompleto": "historial incompleto",
    "sin_movimiento": "poco movimiento",
    "hueco_en_velas": "hueco en las velas",
    "observacion_liviana": "en observación liviana: sin libro en esta rotación",
    "sin_libro": "libro no recibido",
    "libro_incompleto": "libro incompleto",
    "libro_vencido": "libro vencido",
    "conversion_sin_verificar": "conversión a USD sin verificar",
    "profundidad_insuficiente": "sin profundidad para el nocional de referencia",
    "minimo_superior": "el mínimo del catálogo supera el nocional de referencia",
}


@dataclass(frozen=True)
class Ajustes:
    """Hipótesis inicial, versionada y configurable. Los valores por defecto son la fórmula."""
    peso_movimiento: int = 35
    peso_liquidez: int = 35
    peso_costo: int = 30
    velas_requeridas: int = 30       # igual a la ventana que el motor entrega al modelo
    velas_movimiento: int = 15
    tope_rango_pb: D = D("500")
    # Debajo de esta mediana por minuto no se abren entradas: suele ser un subyacente cerrado. 0 lo desactiva.
    movimiento_minimo_pb: D = D("1")
    banda_pb: D = D("10")
    edad_libro_s: int = 30
    nocional_usd: D = D("2500")      # igual al tope de nocional por entrada del motor
    horizonte_swap_h: int = 1
    candidatos: int = 5
    clases: tuple = CLASES_HABILITADAS
    friccion_pb: dict = field(default_factory=lambda: dict(FRICCION_PB))
    # Clase verificada de mercados adicionales, por identificador del catálogo.
    clases_por_mercado: dict = field(default_factory=dict)
    # Plano de datos. Límites oficiales: 64 libros por conexión y 30 históricos por minuto.
    gracia_s: int = 2
    cupo_libros: int = 60
    rotacion_min: int = 5
    cupo_movimiento: int = 50        # % de los lugares rotativos que se asignan por movimiento
    historial_por_minuto: int = 24

    def __post_init__(self):
        if (self.peso_movimiento, self.peso_liquidez, self.peso_costo) != tuple(
                int(x) for x in (self.peso_movimiento, self.peso_liquidez, self.peso_costo)):
            raise ValueError("Los pesos deben ser enteros")
        if min(self.peso_movimiento, self.peso_liquidez, self.peso_costo) < 0 or (
                self.peso_movimiento + self.peso_liquidez + self.peso_costo != 100):
            raise ValueError("Los pesos deben sumar 100")
        if not 2 <= self.velas_movimiento < self.velas_requeridas <= 120:
            raise ValueError("Ventanas de velas inválidas")
        if not D(0) <= self.movimiento_minimo_pb <= D(100):
            raise ValueError("Movimiento mínimo fuera de rango")
        if not 1 <= self.candidatos <= 5:
            raise ValueError("Se envían de 1 a 5 candidatos")
        if not (D(1) <= self.banda_pb <= D(500) and D(1) <= self.tope_rango_pb <= D(10000)
                and D(10) <= self.nocional_usd <= D(2500)):
            raise ValueError("Banda, tope o nocional fuera de rango")
        if not (1 <= self.edad_libro_s <= 600 and 1 <= self.horizonte_swap_h <= 24
                and 1 <= self.gracia_s <= 20 and 1 <= self.rotacion_min <= 60):
            raise ValueError("Tiempos fuera de rango")
        if not (1 <= self.cupo_libros <= 64 and 0 <= self.cupo_movimiento <= 100
                and 1 <= self.historial_por_minuto <= 30):
            raise ValueError("Cuotas fuera de los límites oficiales")
        if not set(self.clases) <= set(COSTOS_OFICIALES) or not (
                set(self.clases_por_mercado.values()) <= set(COSTOS_OFICIALES)):
            raise ValueError("Clase desconocida")
        if not all(isinstance(k, str) and "|" in k for k in self.clases_por_mercado):
            raise ValueError("clases_por_mercado se indica por identificador, por ejemplo binance|DOGEUSDT")

    def datos(self):
        d = {f.name: getattr(self, f.name) for f in fields(self)}
        d["clases"] = list(self.clases)
        d["friccion_pb"] = {k: str(v) for k, v in sorted(self.friccion_pb.items())}
        d["clases_por_mercado"] = dict(sorted(self.clases_por_mercado.items()))
        return {k: str(v) if isinstance(v, D) else v for k, v in d.items()}


def cargar_ajustes(ruta):
    """Lee un archivo JSON de ajustes. Rechaza claves desconocidas y valores fuera de rango."""
    crudo = json.loads(Path(ruta).read_text(encoding="utf-8"))
    if not isinstance(crudo, dict):
        raise ValueError("Los ajustes deben ser un objeto JSON")
    crudo = {k: v for k, v in crudo.items() if not k.startswith("_")}
    validas = {f.name: f for f in fields(Ajustes)}
    if set(crudo) - set(validas):
        raise ValueError("Ajuste desconocido: " + ", ".join(sorted(set(crudo) - set(validas))))
    limpio = {}
    for k, v in crudo.items():
        if k == "clases":
            if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
                raise ValueError("clases debe ser una lista de textos")
            limpio[k] = tuple(v)
        elif k == "clases_por_mercado":
            if not isinstance(v, dict) or not all(isinstance(x, str) for x in v.values()):
                raise ValueError("clases_por_mercado debe relacionar identificadores con clases")
            limpio[k] = dict(v)
        elif k == "friccion_pb":
            if not isinstance(v, dict) or not set(v) <= set(COSTOS_OFICIALES):
                raise ValueError("friccion_pb debe indicar clases conocidas")
            limpio[k] = {c: D(str(x)) for c, x in v.items()}
            if any(not x.is_finite() or not D(0) <= x <= D(100) for x in limpio[k].values()):
                raise ValueError("Fricción fuera de rango")
        elif isinstance(validas[k].default, D):
            if isinstance(v, bool) or not isinstance(v, (int, float, str)):
                raise ValueError(f"{k} debe ser un número")
            limpio[k] = D(str(v))
        else:
            if type(v) is not int:
                raise ValueError(f"{k} debe ser un entero")
            limpio[k] = v
    return Ajustes(**limpio)


@dataclass(frozen=True)
class Libro:
    """Instantánea completa del libro. Bids descendentes y asks ascendentes."""
    t: float        # hora del proveedor en segundos Unix
    bids: tuple     # ((precio, cantidad), ...)
    asks: tuple


@dataclass(frozen=True)
class Observacion:
    """Lo que se sabe de un mercado en un corte. No cambia después de creada."""
    mercado: object     # catalogo.Mercado
    velas: tuple        # ((t, o, h, l, c), ...) de marca, cerradas y ascendentes
    libro: object       # Libro o None
    etapa: int          # 1 observación liviana, 2 ventana completa y libro


@dataclass(frozen=True)
class Fila:
    id: str
    simbolo: str
    clase: str
    etapa: int
    estado: str
    motivo: str
    marca: object = None
    movimiento_pb: object = None
    profundidad_usd: object = None
    spread_pb: object = None
    edad_libro_s: object = None
    comision_pb: object = None
    cruce_pb: object = None
    swap_pb: object = None
    costo_pb: object = None
    motor_pb: object = None
    puesto: object = None
    puntaje: object = None
    p_mov: object = None
    p_liq: object = None
    p_costo: object = None

    @property
    def apto(self):
        return self.estado == "apto"


def mediana(valores):
    orden = sorted(valores)
    n = len(orden)
    return orden[n // 2] if n % 2 else (orden[n // 2 - 1] + orden[n // 2]) / 2


def movimiento(velas, n, tope):
    """Mediana del rango verdadero de las últimas n velas, en pb del cierre anterior."""
    rangos = []
    for previa, vela in zip(velas[-n - 1:-1], velas[-n:]):
        cierre = previa[4]
        rango = max(vela[2], cierre) - min(vela[3], cierre)
        rangos.append(min(tope, rango / cierre * PB))
    return mediana(rangos)


def _cruce(niveles, nocional):
    """Precio medio para ejecutar `nocional` USD contra un lado del libro, o None si no alcanza."""
    resto, cantidad = nocional, D(0)
    for px, sz in niveles:
        valor = px * sz
        if valor >= resto:
            return nocional / (cantidad + resto / px)
        resto -= valor
        cantidad += sz
    return None


def ventana(velas, corte, n):
    """Las últimas n velas cerradas y consecutivas antes del corte, o (None, estado, motivo)."""
    if not velas:
        return None, "sin_datos", MOTIVOS["sin_datos"]
    if velas[-1][0] != corte - 60:
        return None, "sin_marcas_recientes", MOTIVOS["sin_marcas_recientes"]
    ultimas = velas[-n:]
    for i in range(len(ultimas) - 1, 0, -1):
        if ultimas[i][0] - ultimas[i - 1][0] != 60:
            return None, "hueco_en_velas", f"hueco en las velas: falta el minuto {fecha(ultimas[i][0] - 60)}"
    if len(ultimas) < n:
        return None, "historial_incompleto", f"historial incompleto: {len(ultimas)} de {n} velas"
    return ultimas, "apto", ""


def evaluar(obs, corte, aj):
    """Decide si un mercado entra al ranking y calcula sus tres componentes."""
    m = obs.mercado
    base = dict(id=m.id, simbolo=m.simbolo, clase=m.clase, etapa=obs.etapa)
    marca = obs.velas[-1][4] if obs.velas else None
    if m.motivo:
        return Fila(**base, estado="catalogo", motivo=m.motivo, marca=marca)
    velas, estado, motivo = ventana(obs.velas, corte, aj.velas_requeridas)
    if velas is None:
        return Fila(**base, estado=estado, motivo=motivo, marca=marca)
    mov = movimiento(velas, aj.velas_movimiento, aj.tope_rango_pb)
    base.update(marca=marca, movimiento_pb=mov)
    if obs.etapa < 2:
        return Fila(**base, estado="observacion_liviana", motivo=MOTIVOS["observacion_liviana"])
    libro = obs.libro
    if libro is None:
        return Fila(**base, estado="sin_libro", motivo=MOTIVOS["sin_libro"])
    edad = corte - libro.t
    base.update(edad_libro_s=edad)
    if (not libro.bids or not libro.asks or libro.bids[0][0] >= libro.asks[0][0]
            or any(px <= 0 or sz <= 0 for px, sz in libro.bids + libro.asks)):
        return Fila(**base, estado="libro_incompleto", motivo=MOTIVOS["libro_incompleto"])
    medio = (libro.bids[0][0] + libro.asks[0][0]) / 2
    base.update(spread_pb=(libro.asks[0][0] - libro.bids[0][0]) / medio * PB)
    if edad < -5:
        return Fila(**base, estado="libro_vencido", motivo="libro con hora posterior al corte")
    if edad > aj.edad_libro_s:
        return Fila(**base, estado="libro_vencido",
                    motivo=f"libro vencido: {int(edad)} s, máximo {aj.edad_libro_s} s")
    if not m.cotiza_usd:
        return Fila(**base, estado="conversion_sin_verificar", motivo=MOTIVOS["conversion_sin_verificar"])
    banda = aj.banda_pb / PB
    compra = sum(px * sz for px, sz in libro.bids if px >= medio * (1 - banda))
    venta = sum(px * sz for px, sz in libro.asks if px <= medio * (1 + banda))
    base.update(profundidad_usd=min(compra, venta))
    arriba, abajo = _cruce(libro.asks, aj.nocional_usd), _cruce(libro.bids, aj.nocional_usd)
    if arriba is None or abajo is None:
        return Fila(**base, estado="profundidad_insuficiente", motivo=MOTIVOS["profundidad_insuficiente"])
    if aj.nocional_usd < m.nocional_minimo or aj.nocional_usd / medio < m.minimo:
        return Fila(**base, estado="minimo_superior", motivo=MOTIVOS["minimo_superior"])
    comision = 2 * m.comision_pb
    cruce = (arriba - abajo) / medio * PB
    swap = m.swap_diario_pb / 24 * aj.horizonte_swap_h
    base.update(comision_pb=comision, cruce_pb=cruce, swap_pb=swap,
                costo_pb=comision + cruce + swap, motor_pb=comision + 2 * m.friccion_pb + swap)
    if mov < aj.movimiento_minimo_pb:
        # Va al final para que la fila conserve profundidad y costo, también con una posición abierta.
        return Fila(**base, estado="sin_movimiento",
                    motivo=f"poco movimiento: {float(mov):.2f} pb por minuto, mínimo {float(aj.movimiento_minimo_pb):g}")
    return Fila(**base, estado="apto", motivo="")


def percentiles(valores):
    """Percentil 0-100 de cada valor con rango medio en empates. Neutral 50 sin dispersión."""
    n = len(valores)
    orden = sorted(valores)
    if n < 2 or orden[0] == orden[-1]:
        return [Fraction(50)] * n
    salida = []
    for v in valores:
        menores = bisect_left(orden, v)
        iguales = bisect_right(orden, v) - menores
        salida.append((menores + Fraction(iguales - 1, 2)) * 100 / (n - 1))
    return salida


@dataclass(frozen=True)
class Ranking:
    corte: int
    filas: tuple        # aptos por puesto y después los excluidos por identificador
    ajustes: Ajustes

    @property
    def aptos(self):
        return tuple(f for f in self.filas if f.apto)

    def candidatos(self):
        """Hasta cinco, sin relleno y sin duplicados."""
        return self.aptos[:self.ajustes.candidatos]

    def fila(self, simbolo):
        return next((f for f in self.filas if f.simbolo == simbolo), None)

    def datos(self):
        """Filas compactas para el diario. El puesto queda escrito: el panel no reordena."""
        def r(x, d):
            if x is None:
                return None
            x = round(float(x), d)
            return int(x) if x == int(x) else x
        return [[f.simbolo, f.estado, f.motivo or None, f.etapa, f.puesto, r(f.puntaje, 4), r(f.p_mov, 1),
                 r(f.p_liq, 1), r(f.p_costo, 1), r(f.movimiento_pb, 3), r(f.profundidad_usd, 0),
                 r(f.spread_pb, 3), r(f.costo_pb, 3), r(f.cruce_pb, 3),
                 None if f.marca is None else str(f.marca), r(f.edad_libro_s, 0)]
                for f in self.filas if f.estado != "catalogo"]


def clasificar(observaciones, corte, aj):
    """Ranking de un corte. No depende del orden en que llegan las observaciones."""
    filas = [evaluar(o, corte, aj) for o in observaciones]
    aptos = [f for f in filas if f.apto]
    p_mov = percentiles([f.movimiento_pb for f in aptos])
    p_liq = percentiles([f.profundidad_usd for f in aptos])
    p_costo = percentiles([f.costo_pb for f in aptos])
    puntuados = []
    for f, a, b, c in zip(aptos, p_mov, p_liq, p_costo):
        puntaje = (a * aj.peso_movimiento + b * aj.peso_liquidez + (100 - c) * aj.peso_costo) / 100
        puntuados.append(replace(f, puntaje=puntaje, p_mov=a, p_liq=b, p_costo=c))
    puntuados.sort(key=lambda f: (-f.puntaje, f.costo_pb, f.id))
    puntuados = [replace(f, puesto=n) for n, f in enumerate(puntuados, 1)]
    excluidos = sorted((f for f in filas if not f.apto), key=lambda f: f.id)
    return Ranking(corte, tuple(puntuados) + tuple(excluidos), aj)


def sensibilidad(observaciones, corte, aj, variantes):
    """Cuánto cambia la lista enviada al variar los pesos. Para revisar la hipótesis inicial."""
    base = [f.id for f in clasificar(observaciones, corte, aj).candidatos()]
    salida = []
    for pesos in variantes:
        otro = replace(aj, peso_movimiento=pesos[0], peso_liquidez=pesos[1], peso_costo=pesos[2])
        lista = [f.id for f in clasificar(observaciones, corte, otro).candidatos()]
        salida.append({"pesos": list(pesos), "candidatos": lista, "primero_igual": lista[:1] == base[:1],
                       "en_comun": len(set(lista) & set(base))})
    return {"base": base, "variantes": salida}
