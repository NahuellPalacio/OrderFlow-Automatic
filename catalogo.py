"""Catálogo de mercados para el escáner. Solo lectura, sin credenciales y sin órdenes.

Fuente oficial: la operación pública `GET /v1/markets` del entorno de pruebas.
Contrato verificado en la documentación de MyFundedPerps el 24 de diciembre de 2026:

- La respuesta es `{"data": [Market, ...]}`. La operación no define paginación.
- Campos obligatorios: market_id, provider, symbol, coin, size_decimals, max_leverage,
  tick_size, size_step, min_size, min_notional, default_venue, contract_size.
- Campos opcionales y sin documentar: market_type, category, trading_enabled, reduce_only.
- `symbol` es una etiqueta visible. Los datos se piden con `provider` y `coin`.
- El catálogo no publica horarios, sesiones ni moneda de cotización.

Lectura real del catálogo público el 24 de diciembre de 2026: 79 mercados, solo con los
doce campos obligatorios. No publica la clase. Oro, plata, petróleo y acciones figuran
en Binance con código terminado en USDT, igual que las criptos, y el Nasdaq se llama
XYZ100. Por eso la clase de cada instrumento sale de una tabla explícita por
identificador. Lo que no figura en ella queda como «clase sin verificar» y no se usa
para entradas. Nunca se deduce la clase por el sufijo del código.
"""
from dataclasses import dataclass
from decimal import Decimal as D, InvalidOperation
import json
from pathlib import Path
import random
import time
import urllib.error
import urllib.request

from instrumentos import Instrumento, PB, registrar

URL_SANDBOX = "https://sandbox.myfundedperpetuals.com/v1/markets"
MARCA_PRUEBA = "PRUEBA LOCAL"
MAX_BYTES = 8 << 20
PROVEEDORES = ("binance", "bybit", "hyperliquid", "lighter", "fpx", "ostium", "veranta", "composite")
RETIRADOS = ("fpx", "lighter")                  # la documentación indica que ya no publican
PRIORITARIOS = ("NAS100", "SP500", "BTC", "ETH", "SOL", "XRP", "BNB")
# Clase verificada por identificador del catálogo. Los dos índices vienen del piloto 0.3 y de
# la guía de índices de la plataforma. Se amplía con `clases_por_mercado` en escaner.json.
CLASES_VERIFICADAS = {
    "composite|XYZ100": "indice",
    "hyperliquid|xyz:SP500": "indice",
    "binance|BTCUSDT": "cripto",
    "binance|ETHUSDT": "cripto",
    "binance|SOLUSDT": "cripto",
    "binance|XRPUSDT": "cripto",
    "binance|BNBUSDT": "cripto",
}
# Nombre local cuando difiere de la etiqueta del catálogo. NAS100 es el perpetuo XYZ100 de
# MyFundedPerps: no es NQ ni MNQ de CME y no usa sus multiplicadores.
ALIAS = {"composite|XYZ100": "NAS100"}

# Comisión por ejecución y swap diario en puntos básicos, por clase. Guía oficial de
# comisiones consultada el 24 de diciembre de 2026. El swap se cobra en 24 cargos horarios.
COSTOS_OFICIALES = {
    "cripto": (D("3"), D("3")),
    "forex": (D("0.25"), D("0.5")),
    "indice": (D("0.25"), D("1.5")),
    "accion": (D("0.5"), D("1.5")),
    "materia_prima": (D("0.5"), D("1.5")),
}
TEXTO_CLASE = {"cripto": "cripto perpetuo", "indice": "índice perpetuo", "forex": "forex",
               "accion": "acción", "materia_prima": "materia prima"}
# Solo se usa si el catálogo llega a publicar `category`. Hoy no lo hace. Hipótesis revisable.
CATEGORIAS = {
    "crypto": "cripto", "cryptocurrency": "cripto",
    "index": "indice", "indices": "indice",
    "forex": "forex", "fx": "forex",
    "stock": "accion", "stocks": "accion", "equity": "accion", "equities": "accion",
    "commodity": "materia_prima", "commodities": "materia_prima", "metal": "materia_prima",
    "metals": "materia_prima", "energy": "materia_prima",
}
# Fricción de ensayo por lado, en pb. Solo las clases que el motor 0.3 ya tenía modeladas.
FRICCION_PB = {"cripto": D("2"), "indice": D("0.75")}
CLASES_HABILITADAS = ("cripto", "indice")
CAMPOS_OBLIGATORIOS = ("market_id", "provider", "symbol", "coin", "size_decimals", "max_leverage",
                       "tick_size", "size_step", "min_size", "min_notional", "default_venue",
                       "contract_size")


class CatalogoNoDisponible(RuntimeError):
    """No se pudo leer el catálogo. El modo manual sigue disponible."""


@dataclass(frozen=True)
class Mercado:
    id: str                 # market_id, identificador estable
    simbolo: str            # nombre local en el motor y en el diario
    etiqueta: str           # symbol tal como lo publica el catálogo
    proveedor: str
    codigo: str             # coin exacto para pedir datos
    categoria: str          # category tal como llegó, o cadena vacía
    tipo: str               # market_type tal como llegó, o cadena vacía
    clase: str              # clase verificada, o cadena vacía
    habilitado: object      # trading_enabled: True, False o None si no vino
    solo_reduccion: object  # reduce_only: True, False o None si no vino
    principal: bool         # default_venue
    decimales: int
    paso: D
    minimo: D
    nocional_minimo: D
    tick: D
    apalancamiento: D
    comision_pb: object     # por ejecución, o None
    swap_diario_pb: object  # o None
    friccion_pb: object     # hipótesis por lado, o None
    cotiza_usd: bool
    motivo: str             # motivo de exclusión del catálogo, o cadena vacía

    @property
    def apto(self):
        return not self.motivo

    def datos(self):
        """Ficha para el diario. Sin precios ni libros."""
        texto = lambda x: None if x is None else str(x)
        return dict(id=self.id, simbolo=self.simbolo, etiqueta=self.etiqueta, proveedor=self.proveedor, codigo=self.codigo,
                    categoria=self.categoria or None, tipo=self.tipo or None, clase=self.clase or None,
                    habilitado=self.habilitado, solo_reduccion=self.solo_reduccion,
                    minimo=str(self.minimo), paso=str(self.paso),
                    nocional_minimo=str(self.nocional_minimo), tick=str(self.tick),
                    apalancamiento=str(self.apalancamiento), comision_pb=texto(self.comision_pb),
                    swap_diario_pb=texto(self.swap_diario_pb), friccion_pb=texto(self.friccion_pb),
                    horario=None, motivo=self.motivo or None)


def _numero(valor, minimo=D(0)):
    if isinstance(valor, bool) or not isinstance(valor, (int, float, str)):
        raise ValueError("número inválido")
    try:
        n = D(str(valor))
    except InvalidOperation:
        raise ValueError("número inválido") from None
    if not n.is_finite() or n < minimo:
        raise ValueError("número fuera de rango")
    return n


def _cotiza_usd(clase, codigo):
    """La profundidad se convierte a USD como precio por cantidad. Vale si cotiza en USD."""
    if clase == "forex":
        return codigo.upper().endswith("USD")
    return clase in ("cripto", "indice", "accion", "materia_prima")


def normalizar(crudos, clases_habilitadas=CLASES_HABILITADAS, friccion_pb=None, clases_por_mercado=None,
               categorias=None):
    """Convierte la lista del catálogo en fichas con su motivo de exclusión, si lo hay.

    Devuelve (mercados, descartes). Los descartes son entradas ilegibles: se informan
    con su motivo y no se completan con valores supuestos.
    """
    friccion_pb = FRICCION_PB if friccion_pb is None else friccion_pb
    categorias = CATEGORIAS if categorias is None else categorias
    clases = {**CLASES_VERIFICADAS, **(clases_por_mercado or {})}
    mercados, descartes = [], []
    for n, c in enumerate(crudos):
        if not isinstance(c, dict):
            descartes.append({"posicion": n, "motivo": "la entrada no es un objeto"})
            continue
        faltan = [k for k in CAMPOS_OBLIGATORIOS if k not in c]
        try:
            if faltan:
                raise ValueError("faltan campos: " + ", ".join(faltan))
            for k in ("market_id", "provider", "symbol", "coin"):
                if not isinstance(c[k], str) or not c[k].strip() or len(c[k]) > 80:
                    raise ValueError(f"{k} inválido")
            if type(c["size_decimals"]) is not int or not 0 <= c["size_decimals"] <= 18:
                raise ValueError("size_decimals inválido")
            categoria = c.get("category") if isinstance(c.get("category"), str) else ""
            clase = clases.get(c["market_id"].strip()) or categorias.get(categoria.strip().lower(), "")
            comision, swap = COSTOS_OFICIALES.get(clase, (None, None))
            friccion = friccion_pb.get(clase)
            habilitado = c.get("trading_enabled") if isinstance(c.get("trading_enabled"), bool) else None
            reduccion = c.get("reduce_only") if isinstance(c.get("reduce_only"), bool) else None
            proveedor = c["provider"].strip()
            if proveedor in RETIRADOS:
                motivo = "proveedor retirado"
            elif proveedor not in PROVEEDORES:
                motivo = "proveedor fuera de la lista documentada"
            elif habilitado is False:
                motivo = "operación deshabilitada en el catálogo"
            elif reduccion is True:
                motivo = "solo reducción en el catálogo"
            elif not clase:
                motivo = "clase sin verificar: el catálogo no la publica"
            elif clase not in clases_habilitadas:
                motivo = "clase no habilitada: sesión y fricción sin verificar"
            elif friccion is None:
                motivo = "costos sin verificar"
            else:
                motivo = ""
            mercados.append(Mercado(
                id=c["market_id"].strip(), simbolo=ALIAS.get(c["market_id"].strip(), c["symbol"].strip()),
                etiqueta=c["symbol"].strip(), proveedor=proveedor,
                codigo=c["coin"].strip(), categoria=categoria, clase=clase,
                tipo=c.get("market_type") if isinstance(c.get("market_type"), str) else "",
                habilitado=habilitado, solo_reduccion=reduccion, principal=c["default_venue"] is True,
                decimales=c["size_decimals"], paso=_numero(c["size_step"]), minimo=_numero(c["min_size"]),
                nocional_minimo=_numero(c["min_notional"]), tick=_numero(c["tick_size"]),
                apalancamiento=_numero(c["max_leverage"], D(1)), comision_pb=comision,
                swap_diario_pb=swap, friccion_pb=friccion, cotiza_usd=_cotiza_usd(clase, c["coin"]),
                motivo=motivo))
        except ValueError as error:
            descartes.append({"posicion": n, "id": c.get("market_id") if isinstance(c.get("market_id"), str) else None,
                              "motivo": str(error)})
    # Un mismo subyacente no se sigue en dos proveedores: queda el venue principal.
    orden = sorted(mercados, key=lambda m: (not m.principal, bool(m.motivo), m.id))
    vistos, ids, salida = {}, set(), []
    for m in orden:
        clave = m.simbolo.upper()
        if m.id in ids:
            descartes.append({"id": m.id, "motivo": "identificador repetido en el catálogo"})
            continue
        ids.add(m.id)
        if clave in vistos:
            m = Mercado(**{**m.__dict__, "motivo": f"duplicado: mismo subyacente que {vistos[clave]}"})
        else:
            vistos[clave] = m.id
        salida.append(m)
    return sorted(salida, key=lambda m: m.id), descartes


def _leer(texto, origen):
    try:
        cuerpo = json.loads(texto)
    except ValueError:
        raise CatalogoNoDisponible("El catálogo no es JSON válido") from None
    if not isinstance(cuerpo, dict) or not isinstance(cuerpo.get("data"), list):
        raise CatalogoNoDisponible("El catálogo no trae la lista data")
    avisos = []
    # La operación no define paginación. Si aparece una señal, la cobertura es parcial.
    for clave in ("has_more", "next_cursor", "next", "cursor", "next_page"):
        if cuerpo.get(clave):
            avisos.append(f"El catálogo trae «{clave}», que la documentación no define. "
                          "La lista puede estar incompleta.")
    return {"origen": origen, "mercados": cuerpo["data"], "avisos": avisos}


def descargar(abrir=urllib.request.urlopen, dormir=time.sleep, intentos=3, azar=random.random):
    """Lee el catálogo público del entorno de pruebas. No envía ninguna credencial."""
    pedido = urllib.request.Request(URL_SANDBOX, method="GET", headers={
        "Accept": "application/json", "User-Agent": "lector-de-catalogo/1.0"})
    ultimo = "sin respuesta"
    for intento in range(intentos):
        try:
            with abrir(pedido, timeout=15) as r:
                datos = r.read(MAX_BYTES + 1)
            if len(datos) > MAX_BYTES:
                raise CatalogoNoDisponible("El catálogo supera el tamaño admitido")
            return _leer(datos.decode("utf-8"), "sandbox")
        except urllib.error.HTTPError as error:
            ultimo = f"HTTP {error.code}"
            if error.code not in (429, 500, 503):
                break
            pausa = error.headers.get("Retry-After") if error.headers else None
            espera = min(60.0, float(pausa)) if pausa and pausa.isdigit() else 2.0 ** intento + azar()
        except (urllib.error.URLError, OSError, UnicodeDecodeError) as error:
            ultimo = type(error).__name__
            espera = 2.0 ** intento + azar()
        if intento + 1 < intentos:
            dormir(espera)
    raise CatalogoNoDisponible(f"No se pudo leer el catálogo de sandbox ({ultimo}).")


def cargar_local(ruta):
    """Catálogo de prueba. Debe declararse como tal para no confundirse con el oficial."""
    try:
        texto = Path(ruta).read_text(encoding="utf-8")
    except OSError as error:
        raise CatalogoNoDisponible(f"No se pudo abrir el catálogo local ({type(error).__name__}).") from None
    if len(texto) > MAX_BYTES:
        raise CatalogoNoDisponible("El catálogo local supera el tamaño admitido")
    try:
        marca = json.loads(texto).get("origen")
    except (ValueError, AttributeError):
        marca = None
    if marca != MARCA_PRUEBA:
        raise CatalogoNoDisponible(f'Un catálogo local debe declarar "origen": "{MARCA_PRUEBA}".')
    return _leer(texto, "prueba_local")


def cobertura(mercados, descartes=()):
    """Publicados, aptos del catálogo y excluidos con su motivo. Sin datos de mercado todavía."""
    motivos = {}
    for m in mercados:
        if m.motivo:
            clave = m.motivo.split(":")[0]
            motivos[clave] = motivos.get(clave, 0) + 1
    return {"publicados": len(mercados) + len(descartes), "legibles": len(mercados),
            "aptos_catalogo": sum(m.apto for m in mercados), "ilegibles": len(descartes),
            "excluidos_por_motivo": dict(sorted(motivos.items())),
            "prioritarios": {s: next((("apto" if m.apto else m.motivo) for m in mercados
                                      if m.simbolo.upper() == s), "no publicado") for s in PRIORITARIOS}}


def registrar_en_motor(mercados):
    """Da de alta en el motor los instrumentos aptos, con los costos del catálogo y de la guía."""
    for m in mercados:
        if m.apto:
            registrar(m.simbolo, Instrumento(m.proveedor, m.codigo, TEXTO_CLASE[m.clase],
                                             m.comision_pb * PB, m.swap_diario_pb * PB / 24,
                                             m.friccion_pb * PB))
