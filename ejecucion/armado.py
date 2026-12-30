"""Evidencias y armado de Live. El estado armado vive solo en memoria.

Live queda desarmado al instalar, al iniciar, al reiniciar y al cambiar de
cuenta o de nivel. Para armar hacen falta, todas juntas:
  1. habilitación local explícita en la configuración, atada a la cuenta;
  2. evidencia de una prueba de Sandbox completa con esta versión del programa;
  3. evidencia de una conciliación previa en LIVE_READ_ONLY de esta cuenta y nivel;
  4. estado conciliado y sin bloqueos;
  5. una confirmación interactiva en esta sesión, con cuenta, entorno y nivel.

Ingresar una clave, abrir el panel, cargar una configuración anterior o
aprobar Sandbox no arma nada. Las evidencias solo se registran cuando la
prueba corrió contra la plataforma real: un doble de prueba no las produce.
"""
from pathlib import Path
import sqlite3
import threading
import time

from . import VERSION
from .modos import LIVE
from .secretos import enmascarar, redactar
from .transporte import TransporteHTTPS

SANDBOX_COMPLETA = "SANDBOX_COMPLETA"
LIVE_LECTURA = "LIVE_LECTURA_CONCILIADA"
VIGENCIA = {SANDBOX_COMPLETA: 30 * 86400, LIVE_LECTURA: 24 * 3600}


class Evidencias:
    """Registro global de evidencias y del consumo de lecturas por entorno."""

    def __init__(self, ruta, reloj=time.time):
        self.ruta = Path(ruta)
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self.reloj = reloj
        self._candado = threading.Lock()
        self._c = sqlite3.connect(str(self.ruta), isolation_level=None, check_same_thread=False, timeout=15)
        self._c.execute("PRAGMA synchronous=FULL")
        self._c.executescript("""
            CREATE TABLE IF NOT EXISTS evidencias(
                id INTEGER PRIMARY KEY AUTOINCREMENT, tipo TEXT NOT NULL, entorno TEXT NOT NULL,
                cuenta TEXT NOT NULL, nivel INTEGER, version TEXT NOT NULL, real INTEGER NOT NULL,
                t REAL NOT NULL, detalle TEXT);
            CREATE TABLE IF NOT EXISTS lecturas(entorno TEXT NOT NULL, t REAL NOT NULL);
        """)

    @classmethod
    def abrir(cls, estado, reloj=time.time):
        return cls(Path(estado) / "evidencias.sqlite3", reloj)

    def cerrar(self):
        with self._candado:
            self._c.close()

    def registrar(self, tipo, entorno, cuenta, nivel, detalle, transporte):
        """Devuelve True si la evidencia vale. Solo vale con el transporte HTTPS real."""
        real = type(transporte) is TransporteHTTPS
        with self._candado:
            self._c.execute("INSERT INTO evidencias(tipo, entorno, cuenta, nivel, version, real, t, detalle)"
                            " VALUES(?,?,?,?,?,?,?,?)",
                            (tipo, entorno, cuenta, nivel, VERSION, int(real), self.reloj(), redactar(detalle)[:500]))
        return real

    def vigente(self, tipo, cuenta=None, nivel=None):
        """Última evidencia válida de ese tipo, de esta versión y dentro de su vigencia."""
        sql = "SELECT tipo, entorno, cuenta, nivel, t, detalle FROM evidencias WHERE tipo = ? AND real = 1" \
              " AND version = ? AND t >= ?"
        args = [tipo, VERSION, self.reloj() - VIGENCIA[tipo]]
        if cuenta is not None:
            sql += " AND cuenta = ?"
            args.append(cuenta)
        if nivel is not None:
            sql += " AND nivel = ?"
            args.append(nivel)
        with self._candado:
            fila = self._c.execute(sql + " ORDER BY t DESC LIMIT 1", args).fetchone()
        return dict(zip(("tipo", "entorno", "cuenta", "nivel", "t", "detalle"), fila)) if fila else None

    # Consumo de GET: sobrevive al reinicio para no pasarse del presupuesto de la plataforma.
    def lecturas(self, entorno):
        with self._candado:
            self._c.execute("DELETE FROM lecturas WHERE t < ?", (self.reloj() - 3600,))
            return [f[0] for f in self._c.execute("SELECT t FROM lecturas WHERE entorno = ?", (entorno,))]

    def anotar_lectura(self, entorno, t):
        with self._candado:
            self._c.execute("INSERT INTO lecturas(entorno, t) VALUES(?, ?)", (entorno, t))


def frase_de_armado(cuenta, nivel):
    return f"ARMAR LIVE {enmascarar(cuenta)} NIVEL {nivel}"


def requisitos_live(config, evidencias, cuenta, nivel, bloqueos=()):
    """Lista de lo que falta para poder armar. Vacía si se puede pedir la confirmación."""
    faltan = []
    if config.modo != LIVE:
        faltan.append("El modo configurado no es LIVE.")
    if not config.live_habilitado(cuenta):
        faltan.append("Falta la habilitación local explícita de Live para esta cuenta (live.habilitado y "
                      "live.habilitado_para_cuenta en ejecucion.json).")
    if nivel is None or config.nivel_declarado != nivel:
        faltan.append("El nivel inferido de la cuenta no coincide con el nivel declarado.")
    if evidencias.vigente(SANDBOX_COMPLETA) is None:
        faltan.append("Falta la evidencia de una prueba de Sandbox completa con esta versión (PRUEBA-SANDBOX.cmd).")
    if nivel is not None and evidencias.vigente(LIVE_LECTURA, cuenta, nivel) is None:
        faltan.append("Falta una conciliación en LIVE_READ_ONLY de esta cuenta y este nivel en las últimas 24 horas.")
    if bloqueos:
        faltan.append("Hay bloqueos activos: " + ", ".join(sorted(bloqueos)) + ".")
    return faltan


def armar_live(config, evidencias, autorizacion, cuenta, entorno, nivel, bloqueos, preguntar):
    """Arma la sesión si se cumplen los requisitos y el titular escribe la frase exacta.

    `preguntar` recibe el texto a mostrar y devuelve lo que escribió el titular.
    Devuelve (armado, motivos). Nunca guarda el resultado para otro arranque.
    """
    if autorizacion.modo != LIVE or entorno != "live":
        return False, ["Solo se arma una sesión LIVE contra el entorno live."]
    faltan = requisitos_live(config, evidencias, cuenta, nivel, bloqueos)
    if faltan:
        return False, faltan
    frase = frase_de_armado(cuenta, nivel)
    escrito = preguntar(
        f"Vas a habilitar ENTRADAS REALES en el desafío. Entorno LIVE · cuenta {enmascarar(cuenta)} · nivel {nivel}.\n"
        f"Límites: una posición, USD {config.limites.riesgo} de riesgo estimado por entrada.\n"
        f"Para armar esta sesión escribí exactamente: {frase}\n> ")
    if (escrito or "").strip() != frase:
        return False, ["La confirmación no coincide. Live sigue desarmado."]
    autorizacion.armar(cuenta, nivel)
    return True, []
