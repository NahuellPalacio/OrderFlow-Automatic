"""Identificadores de MyFundedPerps y costos estándar de la simulación."""
from dataclasses import dataclass
from decimal import Decimal as D
from functools import lru_cache
import re

PB = D("0.0001")
PRESELECCION = ("NAS100", "BTCUSDT", "ETHUSDT")


@dataclass(frozen=True)
class Instrumento:
    proveedor: str
    simbolo: str
    clase: str
    comision: D
    swap: D
    friccion: D


# El precio de marca es la referencia del ensayo. La fricción es una hipótesis
# de ejecución por lado. No hay multiplicador ni roll de futuros del CME.
INDICES = {
    "NAS100": Instrumento("composite", "XYZ100", "índice perpetuo",
                          D("0.000025"), D("0.00015")/24, D("0.75")*PB),
    "SP500": Instrumento("hyperliquid", "xyz:SP500", "índice perpetuo",
                         D("0.000025"), D("0.00015")/24, D("0.75")*PB),
}


# Instrumentos del catálogo que registra el escáner automático. El modo manual no lo usa.
REGISTRO = {}


def registrar(nombre, instrumento):
    """Alta de un instrumento verificado del catálogo. Sus costos los fija quien lo registra."""
    if not isinstance(nombre,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9:._-]{0,39}",nombre):
        raise ValueError("Nombre de instrumento inválido")
    if nombre.upper() in ("NQ","MNQ") or not isinstance(instrumento,Instrumento):
        raise ValueError("Instrumento no admitido. NQ y MNQ son distintos.")
    for costo in (instrumento.comision,instrumento.swap,instrumento.friccion):
        if not isinstance(costo,D) or not costo.is_finite() or not 0 <= costo <= D("0.01"):
            raise ValueError("Costo de instrumento sin verificar")
    REGISTRO[nombre] = instrumento
    return instrumento


@lru_cache(maxsize=128)
def _ficha_fija(s):
    if s in INDICES:
        return INDICES[s]
    if isinstance(s,str) and re.fullmatch(r"[A-Z0-9]{2,22}USDT",s):
        return Instrumento("binance", s, "cripto perpetuo",
                           D("0.0003"), D("0.0003")/24, 2*PB)
    raise ValueError("Mercado no admitido. Usá NAS100, SP500 o un perpetuo cripto USDT. NQ y MNQ son distintos.")


def ficha(s):
    if isinstance(s,str) and s in REGISTRO:
        return REGISTRO[s]
    return _ficha_fija(s)


def seleccionar(texto):
    nombres = tuple(texto.upper().replace(","," ").split()) if texto.strip() else PRESELECCION
    if not 1 <= len(nombres) <= 8 or len(set(nombres))!=len(nombres):
        raise ValueError("Elegí de 1 a 8 mercados distintos.")
    for s in nombres:
        ficha(s)
    return nombres
