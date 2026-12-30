"""Configuración local de la ejecución. Sin el archivo, el modo es LOCAL.

`ejecucion.json` vive en la carpeta del proyecto y no contiene secretos. Es el
interruptor de función: `modo` vuelve a LOCAL con `VOLVER-A-LOCAL.cmd`. Una
configuración incompleta o inválida deja el sistema en LOCAL y sin escrituras.
Los límites internos solo se pueden ajustar hacia valores más restrictivos.
"""
from dataclasses import dataclass, field
from decimal import Decimal as D, InvalidOperation
import json
import os
from pathlib import Path

from motor import CORTE_DIA, NOTIONAL_MAX, RESERVA, RIESGO

from .errores import ConfiguracionInvalida
from .modos import LIVE, LOCAL, MODOS
from .secretos import contiene_clave

NOMBRE = "ejecucion.json"
RACHA_MAXIMA = 3


@dataclass(frozen=True)
class Limites:
    """Límites internos de v0.3. Siempre se aplica la condición más restrictiva."""
    riesgo: D = RIESGO                 # riesgo estimado por entrada, USD
    nocional: D = NOTIONAL_MAX         # nocional máximo por entrada, USD
    perdida_dia: D = CORTE_DIA         # pérdida diaria que pausa, USD
    reserva: D = RESERVA               # reserva sobre el piso, USD
    racha: int = RACHA_MAXIMA          # pérdidas consecutivas que pausan
    posiciones: int = 1                # una posición global, sin excepciones


@dataclass(frozen=True)
class Ejecucion:
    deslizamiento_pb: D = D("10")          # tolerancia explícita de la entrada de mercado
    deslizamiento_salida_pb: D = D("10")   # hipótesis de deslizamiento del stop al estimar riesgo
    apalancamiento: D = D("1")
    modo_margen: str = "isolated"
    vigencia_envio_s: int = 10             # plazo para enviar después de la apertura prevista
    gracia_proteccion_s: int = 8           # espera de las salidas nativas tras el fill
    cotizacion_max_s: int = 5              # antigüedad máxima de la cotización ejecutable
    control_riesgo_s: int = 180            # lectura de riesgo de la cuenta con posición abierta
    sincronizacion_max_s: int = 120        # antigüedad máxima del estado conciliado para entrar


@dataclass(frozen=True)
class PruebaSandbox:
    habilitada: bool = False
    mercado: str = "BTCUSDT"
    lado: str = "LONG"
    stop_pb: int = 50
    objetivo_pb: int = 100


@dataclass(frozen=True)
class Live:
    habilitado: bool = False
    habilitado_para_cuenta: str = ""


@dataclass(frozen=True)
class Config:
    modo: str = LOCAL
    cuenta_permitida: str = ""
    nivel_declarado: int | None = None
    vence_declarado_utc: str | None = None
    limites: Limites = field(default_factory=Limites)
    ejecucion: Ejecucion = field(default_factory=Ejecucion)
    sandbox: PruebaSandbox = field(default_factory=PruebaSandbox)
    live: Live = field(default_factory=Live)
    avisos: tuple = ()
    origen: str = "predeterminada"

    def live_habilitado(self, cuenta):
        """Habilitación local explícita, atada a una cuenta. No arma Live por sí sola."""
        return (self.modo == LIVE and self.live.habilitado and bool(cuenta)
                and self.live.habilitado_para_cuenta == cuenta == self.cuenta_permitida)


def _claves(dato, permitidas, donde):
    if not isinstance(dato, dict):
        raise ConfiguracionInvalida(f"{donde} debe ser un objeto")
    extra = set(dato) - set(permitidas)
    if extra:
        raise ConfiguracionInvalida(f"Claves desconocidas en {donde}: {', '.join(sorted(extra))}")
    return dato


def _decimal(valor, donde, minimo=D(0), maximo=None):
    try:
        if isinstance(valor, bool) or not isinstance(valor, (str, int)):
            raise InvalidOperation
        d = D(str(valor))
    except InvalidOperation:
        raise ConfiguracionInvalida(f"{donde} debe ser un número escrito como texto o entero") from None
    if not d.is_finite() or d <= minimo or (maximo is not None and d > maximo):
        raise ConfiguracionInvalida(f"{donde} está fuera de rango")
    return d


def _entero(valor, donde, minimo, maximo):
    if type(valor) is not int or not minimo <= valor <= maximo:
        raise ConfiguracionInvalida(f"{donde} debe ser un entero entre {minimo} y {maximo}")
    return valor


def _sin_secretos(dato, donde="configuración"):
    if isinstance(dato, dict):
        for k, v in dato.items():
            _sin_secretos(k, donde)
            _sin_secretos(v, donde)
    elif isinstance(dato, list):
        for v in dato:
            _sin_secretos(v, donde)
    elif contiene_clave(dato):
        raise ConfiguracionInvalida("La configuración no puede contener claves. Se ingresan por consola.")


def interpretar(dato, origen="memoria"):
    """Valida un objeto de configuración ya leído. Lanza ConfiguracionInvalida."""
    _sin_secretos(dato)
    raiz = _claves(dato, ("modo", "cuenta_permitida", "nivel_declarado", "vence_declarado_utc",
                          "limites", "ejecucion", "sandbox", "live", "_comentario"), "la configuración")
    avisos = []
    modo = raiz.get("modo", LOCAL)
    if modo not in MODOS:
        raise ConfiguracionInvalida(f"modo debe ser uno de {', '.join(MODOS)}")
    cuenta = raiz.get("cuenta_permitida", "")
    if not isinstance(cuenta, str) or len(cuenta) > 128 or any(c.isspace() for c in cuenta):
        raise ConfiguracionInvalida("cuenta_permitida debe ser el identificador exacto de una cuenta")
    nivel = raiz.get("nivel_declarado")
    if nivel is not None:
        _entero(nivel, "nivel_declarado", 1, 5)
    vence = raiz.get("vence_declarado_utc")
    if vence is not None:
        from motor import leer_fecha
        try:
            leer_fecha(vence)
        except (ValueError, TypeError):
            raise ConfiguracionInvalida("vence_declarado_utc debe tener el formato AAAA-MM-DDTHH:MM:SSZ") from None

    base = Limites()
    lim = _claves(raiz.get("limites", {}), ("riesgo_usd", "nocional_max_usd", "perdida_diaria_usd",
                                              "reserva_usd", "perdidas_consecutivas"), "limites")

    def mas_estricto(clave, tope, mayor_es_estricto=False):
        if clave not in lim:
            return tope
        v = _decimal(lim[clave], f"limites.{clave}")
        relajado = v < tope if mayor_es_estricto else v > tope
        if relajado:
            avisos.append(f"limites.{clave} no puede relajar el valor de v0.3. Se usa {tope}.")
            return tope
        return v

    racha = base.racha
    if "perdidas_consecutivas" in lim:
        racha = min(base.racha, _entero(lim["perdidas_consecutivas"], "limites.perdidas_consecutivas", 1, 99))
    limites = Limites(riesgo=mas_estricto("riesgo_usd", base.riesgo),
                      nocional=mas_estricto("nocional_max_usd", base.nocional),
                      perdida_dia=mas_estricto("perdida_diaria_usd", base.perdida_dia),
                      reserva=mas_estricto("reserva_usd", base.reserva, mayor_es_estricto=True),
                      racha=racha)

    ej = _claves(raiz.get("ejecucion", {}), ("deslizamiento_pb", "deslizamiento_salida_pb", "apalancamiento",
                                               "modo_margen", "vigencia_envio_s", "gracia_proteccion_s",
                                               "cotizacion_max_s", "control_riesgo_s",
                                               "sincronizacion_max_s"), "ejecucion")
    pred = Ejecucion()
    margen = ej.get("modo_margen", pred.modo_margen)
    if margen not in ("isolated", "cross"):
        raise ConfiguracionInvalida("ejecucion.modo_margen debe ser isolated o cross")
    ejecucion = Ejecucion(
        deslizamiento_pb=_decimal(ej.get("deslizamiento_pb", str(pred.deslizamiento_pb)),
                                  "ejecucion.deslizamiento_pb", maximo=D(100)),
        deslizamiento_salida_pb=_decimal(ej.get("deslizamiento_salida_pb", str(pred.deslizamiento_salida_pb)),
                                         "ejecucion.deslizamiento_salida_pb", maximo=D(500)),
        apalancamiento=_decimal(ej.get("apalancamiento", str(pred.apalancamiento)),
                                "ejecucion.apalancamiento", maximo=D(5)),
        modo_margen=margen,
        vigencia_envio_s=_entero(ej.get("vigencia_envio_s", pred.vigencia_envio_s), "ejecucion.vigencia_envio_s", 2, 45),
        gracia_proteccion_s=_entero(ej.get("gracia_proteccion_s", pred.gracia_proteccion_s),
                                    "ejecucion.gracia_proteccion_s", 2, 60),
        cotizacion_max_s=_entero(ej.get("cotizacion_max_s", pred.cotizacion_max_s), "ejecucion.cotizacion_max_s", 1, 30),
        control_riesgo_s=_entero(ej.get("control_riesgo_s", pred.control_riesgo_s), "ejecucion.control_riesgo_s", 60, 3600),
        sincronizacion_max_s=_entero(ej.get("sincronizacion_max_s", pred.sincronizacion_max_s),
                                     "ejecucion.sincronizacion_max_s", 30, 900))

    sb = _claves(raiz.get("sandbox", {}), ("prueba_habilitada", "mercado_prueba", "lado_prueba",
                                            "stop_pb", "objetivo_pb"), "sandbox")
    ps = PruebaSandbox()
    if not isinstance(sb.get("prueba_habilitada", False), bool):
        raise ConfiguracionInvalida("sandbox.prueba_habilitada debe ser true o false")
    lado = sb.get("lado_prueba", ps.lado)
    if lado not in ("LONG", "SHORT"):
        raise ConfiguracionInvalida("sandbox.lado_prueba debe ser LONG o SHORT")
    mercado = sb.get("mercado_prueba", ps.mercado)
    from instrumentos import ficha
    try:
        ficha(mercado)
    except (ValueError, TypeError):
        raise ConfiguracionInvalida("sandbox.mercado_prueba no es un mercado admitido") from None
    sandbox = PruebaSandbox(habilitada=sb.get("prueba_habilitada", False), mercado=mercado, lado=lado,
                            stop_pb=_entero(sb.get("stop_pb", ps.stop_pb), "sandbox.stop_pb", 1, 5000),
                            objetivo_pb=_entero(sb.get("objetivo_pb", ps.objetivo_pb), "sandbox.objetivo_pb", 1, 5000))

    lv = _claves(raiz.get("live", {}), ("habilitado", "habilitado_para_cuenta"), "live")
    if not isinstance(lv.get("habilitado", False), bool) or not isinstance(lv.get("habilitado_para_cuenta", ""), str):
        raise ConfiguracionInvalida("live.habilitado debe ser true o false y live.habilitado_para_cuenta un texto")
    live = Live(habilitado=lv.get("habilitado", False), habilitado_para_cuenta=lv.get("habilitado_para_cuenta", ""))
    if modo != LOCAL and not cuenta:
        raise ConfiguracionInvalida("Los modos externos exigen cuenta_permitida con la única cuenta elegida")
    return Config(modo=modo, cuenta_permitida=cuenta, nivel_declarado=nivel, vence_declarado_utc=vence,
                  limites=limites, ejecucion=ejecucion, sandbox=sandbox, live=live,
                  avisos=tuple(avisos), origen=origen)


def cargar(carpeta):
    """Configuración efectiva. Sin archivo devuelve LOCAL. Con archivo inválido lanza."""
    ruta = Path(carpeta) / NOMBRE
    if not ruta.is_file():
        return Config()
    try:
        dato = json.loads(ruta.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise ConfiguracionInvalida(f"No se pudo leer {NOMBRE}. Revisá que sea JSON válido.") from None
    return interpretar(dato, origen=NOMBRE)


def cargar_segura(carpeta):
    """Como `cargar`, pero ante cualquier problema queda en LOCAL y explica el motivo."""
    try:
        return cargar(carpeta), None
    except ConfiguracionInvalida as error:
        return Config(origen="LOCAL por configuración inválida"), str(error)


def volver_a_local(carpeta):
    """Interruptor de función: deja modo LOCAL y Live deshabilitado. Conserva lo demás."""
    ruta = Path(carpeta) / NOMBRE
    if not ruta.is_file():
        return False
    try:
        dato = json.loads(ruta.read_text(encoding="utf-8-sig"))
        if not isinstance(dato, dict):
            raise ValueError
    except (OSError, ValueError):
        dato = {}
    dato["modo"] = LOCAL
    live = dato.get("live") if isinstance(dato.get("live"), dict) else {}
    live["habilitado"] = False
    live["habilitado_para_cuenta"] = ""
    dato["live"] = live
    temporal = ruta.with_name(ruta.name + ".tmp")
    temporal.write_text(json.dumps(dato, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporal, ruta)
    return True
