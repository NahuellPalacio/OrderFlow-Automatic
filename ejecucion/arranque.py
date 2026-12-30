"""Armado de una sesión externa: cliente del entorno, cuenta única, candado y registro."""
from pathlib import Path
import time

from .armado import Evidencias
from .candado import Candado
from .cliente import PresupuestoGET, cliente_de
from .errores import CandadoOcupado, DestinoNoPermitido
from .modos import LIVE, LIVE_READ_ONLY, entorno_de
from .registro import Libro, carpeta_de
from .transporte import TransporteHTTPS

RAIZ = Path(__file__).resolve().parent.parent
ESTADO = RAIZ / "estado"
NOMBRE_CANDADO = "operando.lock"


def abrir_cliente(modo, clave, evidencias, autorizacion=None, transporte=None, reloj=time.time):
    """Cliente del entorno del modo, con el presupuesto de lecturas que sobrevive al reinicio."""
    entorno = entorno_de(modo)
    presupuesto = PresupuestoGET(entorno, reloj, evidencias.lecturas(entorno.nombre),
                                 lambda t: evidencias.anotar_lectura(entorno.nombre, t))
    return cliente_de(modo, clave, transporte or TransporteHTTPS(), autorizacion,
                      presupuesto=presupuesto, reloj=reloj)


def elegir_cuenta(cliente, config, modo):
    """Comprueba entorno y alcance de la clave y fija la única cuenta permitida."""
    cliente.verificar_entorno()
    cuentas = cliente.cuentas()
    if not any(c.get("id") == config.cuenta_permitida for c in cuentas):
        raise DestinoNoPermitido("La cuenta permitida de la configuración no está al alcance de esta clave.")
    if modo in (LIVE, LIVE_READ_ONLY) and len(cuentas) != 1:
        raise DestinoNoPermitido(
            f"La clave ve {len(cuentas)} cuentas. En Live debe estar restringida a una sola (Selected Accounts).")
    cliente.fijar_cuenta(config.cuenta_permitida)
    return next(c for c in cuentas if c.get("id") == config.cuenta_permitida)


def candado_de(estado, entorno, cuenta):
    return Candado(carpeta_de(estado, entorno, cuenta) / NOMBRE_CANDADO)


def hay_ejecutor_activo(estado, entorno, cuenta):
    """True si otro proceso tiene tomada esta cuenta en este entorno."""
    candado = candado_de(estado, entorno, cuenta)
    try:
        candado.tomar()
    except CandadoOcupado:
        return True
    candado.soltar()
    return False


def libros_existentes(estado, cuenta):
    """Entornos que ya tienen un registro para esa cuenta."""
    return [entorno for entorno in ("sandbox", "live")
            if (carpeta_de(estado, entorno, cuenta) / "libro.sqlite3").is_file()]


def abrir_libro(estado, entorno, cuenta, reloj=time.time):
    return Libro.abrir(estado, entorno, cuenta, reloj)


def abrir_evidencias(estado, reloj=time.time):
    return Evidencias.abrir(estado, reloj)
