"""Reglas de Ascent, límites internos y cálculo de tamaño. Todo con Decimal.

Las constantes de Ascent y los límites de v0.3 salen de `motor.py`: una sola
fuente. El tamaño siempre se redondea hacia menor exposición y el riesgo se
vuelve a evaluar después de redondear. Un stop no garantiza el precio de
salida: el riesgo estimado es una hipótesis, no un tope asegurado.
"""
from dataclasses import dataclass
from decimal import Decimal as D, ROUND_CEILING, ROUND_FLOOR

from instrumentos import PB, ficha
from motor import DIA, INICIO, OBJETIVOS, PISO, PLAZO, PREMIOS

from .formato import dec

METAS = tuple(INICIO + o for o in OBJETIVOS)        # 5.250, 5.400, 5.500, 5.750, 5.950
NIVEL_OBJETIVO = 4                                   # premio del proyecto: USD 1.350 tras el reparto
PREMIO_OBJETIVO = PREMIOS[NIVEL_OBJETIVO - 1]
DIAS_POR_NIVEL = PLAZO // DIA
SANDBOX_INICIO = D("100000")
MINIMO_ORDEN_USD = D("10")                           # mínimo por orden documentado por la plataforma

# Fuente que dispara TP/SL y referencia para estimar equity, por proveedor.
# Docs: trading-with-api y trading-guide (2026-12-24). El disparo por «Last» en
# Binance, Bybit y Hyperliquid puede activarse con una sola operación pequeña.
FUENTES = {
    "binance": ("último precio operado", "punto medio del libro"),
    "bybit": ("último precio operado", "punto medio del libro"),
    "hyperliquid": ("último precio operado", "punto medio del libro"),
    "composite": ("precio de marca (medio)", "punto medio del libro"),
    "veranta": ("precio de marca (medio)", "tick de marca"),
    "ostium": ("precio de marca (medio)", "tick de marca"),
}


class Veto(Exception):
    """La entrada no se envía. `motivo` queda en el diario."""

    def __init__(self, motivo):
        super().__init__(motivo)
        self.motivo = motivo


def meta_de(nivel):
    return METAS[nivel - 1]


def nivel_por_meta(meta):
    """Nivel de Ascent cuya meta de equity coincide. None si no coincide ninguna."""
    if meta is None:
        return None
    for nivel, valor in enumerate(METAS, 1):
        if abs(valor - meta) <= D("0.01"):
            return nivel
    return None


@dataclass(frozen=True)
class ReglasMercado:
    simbolo: str            # nombre local, por ejemplo NAS100
    market_id: str          # identificador de la plataforma, por ejemplo binance|BTCUSDT
    proveedor: str
    tick: D
    paso: D
    minimo: D
    nocional_minimo: D
    apalancamiento_max: D
    categoria: str | None


def reglas_de(simbolo, catalogo):
    """Busca el mercado en el catálogo oficial por proveedor y código de datos exactos."""
    inst = ficha(simbolo)
    hallados = [m for m in catalogo if isinstance(m, dict)
                and m.get("provider") == inst.proveedor and m.get("coin") == inst.simbolo]
    if len(hallados) != 1:
        raise Veto(f"identidad de {simbolo} ausente o ambigua en el catálogo de la plataforma")
    m = hallados[0]
    if m.get("trading_enabled") is False:
        raise Veto(f"{simbolo} no admite operaciones en este momento")
    if m.get("reduce_only") is True:
        raise Veto(f"{simbolo} está en modo de solo reducción")
    campos = {k: dec(m.get(k)) for k in ("tick_size", "size_step", "min_size", "min_notional", "max_leverage")}
    if (not isinstance(m.get("market_id"), str) or any(v is None for v in campos.values())
            or campos["tick_size"] <= 0 or campos["size_step"] <= 0 or campos["min_size"] < 0
            or dec(m.get("contract_size")) != 1):
        raise Veto(f"reglas de {simbolo} incompletas en el catálogo")
    return ReglasMercado(simbolo, m["market_id"], inst.proveedor, campos["tick_size"], campos["size_step"],
                         campos["min_size"], campos["min_notional"], campos["max_leverage"],
                         m.get("category") or m.get("market_type"))


@dataclass(frozen=True)
class Cotizacion:
    bid: D
    ask: D
    mid: D
    t: float                # hora de la cotización en segundos
    ejecutable: bool | None
    peor: D | None          # peor precio estimado para el tamaño pedido
    comision: D | None      # fracción por lado informada por la plataforma


def cotizacion_de(dato):
    """Cotización ejecutable reciente. No es el cierre de una vela."""
    if not isinstance(dato, dict) or dato.get("status") != "ok":
        raise Veto("la plataforma no entregó una cotización ejecutable")
    bid, ask, mid = dec(dato.get("bid")), dec(dato.get("ask")), dec(dato.get("mid"))
    if None in (bid, ask, mid) or not 0 < bid <= mid <= ask or type(dato.get("time")) is not int:
        raise Veto("cotización incompleta o cruzada")
    comision = dec(dato.get("fee_bps"))
    return Cotizacion(bid, ask, mid, dato["time"] / 1000, dato.get("fillable"), dec(dato.get("worst_price")),
                      None if comision is None else comision * PB)


@dataclass(frozen=True)
class Plan:
    simbolo: str
    lado: str               # buy o sell
    cantidad: D
    esperado: D             # punto medio observado; la plataforma no lo usa para ejecutar
    stop: D
    objetivo: D
    entrada_peor: D
    riesgo: D
    nocional: D
    margen: D
    tolerancia_pb: D
    comision: D
    fuente_disparo: str
    referencia_equity: str


def redondear(valor, paso, arriba):
    return (valor / paso).to_integral_value(rounding=ROUND_CEILING if arriba else ROUND_FLOOR) * paso


def presupuesto_de_riesgo(limites, eq_ref, base_dia):
    """La condición más restrictiva entre el tope por entrada, la reserva y el corte diario."""
    return min(limites.riesgo, eq_ref - PISO - limites.reserva, eq_ref - base_dia + limites.perdida_dia)


def dimensionar(simbolo, accion, stop_pb, objetivo_pb, cot, reglas, limites, cfg, eq_ref, base_dia,
                politica=None, disponible=None, cantidad_max=None):
    """Tamaño, stop y objetivo de una entrada de mercado. Lanza Veto si no corresponde abrir."""
    if accion not in ("LONG", "SHORT") or not (1 <= stop_pb <= 5000 and 1 <= objetivo_pb <= 5000):
        raise Veto("propuesta fuera del contrato de decisión")
    inst = ficha(simbolo)
    signo = 1 if accion == "LONG" else -1
    politica = politica or {}
    topes = politica.get("slippage_tolerance_bps") or {}
    tolerancia = cfg.deslizamiento_pb
    tope_proveedor = dec((topes.get("market_order_maximum_by_provider") or {}).get(reglas.proveedor))
    if tope_proveedor is not None:
        tolerancia = min(tolerancia, tope_proveedor)
    minimo_tolerancia = dec(topes.get("min"))
    if tolerancia <= 0 or (minimo_tolerancia is not None and tolerancia < minimo_tolerancia):
        raise Veto("la tolerancia de deslizamiento configurada no es admisible para este mercado")
    if cfg.apalancamiento > reglas.apalancamiento_max:
        raise Veto("el apalancamiento configurado supera el máximo del mercado")

    ref = cot.mid
    # Redondeo hacia la entrada: stop más cercano (menor pérdida) y objetivo más cercano.
    stop = redondear(ref * (1 - signo * stop_pb * PB), reglas.tick, arriba=signo == 1)
    objetivo = redondear(ref * (1 + signo * objetivo_pb * PB), reglas.tick, arriba=signo == -1)
    if signo == 1 and not (0 < stop < cot.bid and objetivo > cot.ask):
        raise Veto("stop u objetivo quedan del lado incorrecto del precio tras redondear")
    if signo == -1 and not (stop > cot.ask and 0 < objetivo < cot.bid):
        raise Veto("stop u objetivo quedan del lado incorrecto del precio tras redondear")

    comision = max(inst.comision, cot.comision or D(0))
    toque = cot.ask if signo == 1 else cot.bid
    entrada = toque * (1 + signo * tolerancia * PB)
    if cot.peor is not None:
        entrada = max(entrada, cot.peor) if signo == 1 else min(entrada, cot.peor)
    salida = stop * (1 - signo * cfg.deslizamiento_salida_pb * PB)
    costo_unidad = abs(entrada - salida) + (entrada + salida) * comision + ref * inst.swap
    toma = objetivo * (1 - signo * cfg.deslizamiento_salida_pb * PB)
    if signo * (toma - entrada) <= (entrada + toma) * comision + ref * inst.swap:
        raise Veto("objetivo insuficiente tras costos")

    presupuesto = presupuesto_de_riesgo(limites, eq_ref, base_dia)
    if presupuesto < 1:
        raise Veto("margen de riesgo insuficiente")
    topes_cantidad = [presupuesto / costo_unidad, limites.nocional / entrada]
    tope_politica = dec((politica.get("limits") or {}).get("max_position_value_usd"))
    if tope_politica is not None and tope_politica > 0:
        topes_cantidad.append(tope_politica / entrada)
    if cantidad_max is not None:
        topes_cantidad.append(cantidad_max)
    cantidad = redondear(min(topes_cantidad), reglas.paso, arriba=False)
    minimo_nocional = max(reglas.nocional_minimo, MINIMO_ORDEN_USD,
                          dec((politica.get("limits") or {}).get("min_order_notional_usd")) or D(0))
    if cantidad <= 0 or cantidad < reglas.minimo or cantidad * toque < minimo_nocional:
        raise Veto("el tamaño mínimo del mercado supera el presupuesto de riesgo")
    riesgo = cantidad * costo_unidad
    nocional = cantidad * entrada
    margen = nocional / cfg.apalancamiento
    if riesgo > presupuesto or nocional > limites.nocional:       # no debería ocurrir tras redondear hacia abajo
        raise Veto("el riesgo recalculado supera el presupuesto")
    if disponible is not None and margen > disponible:
        raise Veto("margen disponible insuficiente en la cuenta")
    disparo, referencia = FUENTES.get(reglas.proveedor, ("sin documentar", "sin documentar"))
    return Plan(simbolo, "buy" if signo == 1 else "sell", cantidad, ref, stop, objetivo, entrada, riesgo,
                nocional, margen, tolerancia, comision, disparo, referencia)


class ControlRiesgo:
    """Saldo inicial del día, racha, pausa y corte preventivo. Persisten en el registro.

    Reiniciar el programa no reinicia nada de esto. El cambio de día UTC renueva
    la base diaria, la racha y la pausa diaria, igual que el motor de v0.3. El
    corte preventivo no se levanta solo.
    """

    def __init__(self, libro, limites):
        self.libro, self.limites = libro, limites

    def estado(self):
        r = self.libro.riesgo()
        return dict(dia=r["dia"], base_dia=dec(r["base_dia"]), racha=r["racha"] or 0,
                    pausa=bool(r["pausa_dia"]), corte=bool(r["corte"]))

    def al_dia(self, ahora, eq_ref):
        """Devuelve True si empezó un día UTC nuevo (o si es la primera referencia)."""
        r = self.libro.riesgo()
        hoy = int(ahora // DIA)
        if r["dia"] == hoy and r["base_dia"] is not None:
            return False
        if eq_ref is None:
            return False
        self.libro.guardar_riesgo(dia=hoy, base_dia=eq_ref, racha=0, pausa_dia=0)
        return True

    def tras_cierre(self, pnl_neto, eq_ref):
        r = self.estado()
        racha = r["racha"] + 1 if pnl_neto < 0 else 0
        pausa = r["pausa"] or racha >= self.limites.racha or (
            r["base_dia"] is not None and eq_ref <= r["base_dia"] - self.limites.perdida_dia)
        corte = r["corte"] or eq_ref <= PISO + self.limites.reserva
        self.libro.guardar_riesgo(racha=racha, pausa_dia=int(pausa), corte=int(corte))
        return dict(racha=racha, pausa=pausa, corte=corte)

    def vigilar(self, eq_ref):
        """Motivo de corte con posición abierta, o None. Mismo orden que el motor."""
        if eq_ref is None:
            return None
        base = self.estado()["base_dia"]
        if eq_ref <= PISO:
            return "PISO"
        if eq_ref <= PISO + self.limites.reserva:
            return "RESERVA"
        if base is not None and eq_ref <= base - self.limites.perdida_dia:
            return "CORTE_DIA"
        return None

    def marcar(self, motivo):
        if motivo in ("PISO", "RESERVA"):
            self.libro.guardar_riesgo(corte=1)
        elif motivo == "CORTE_DIA":
            self.libro.guardar_riesgo(pausa_dia=1)

    def causas(self):
        r = self.estado()
        return (["CORTE_INTERNO"] if r["corte"] else []) + (["PAUSA_DIARIA"] if r["pausa"] else [])
