"""Armado común: plataforma falsa, reloj controlado y registros en carpetas temporales."""
from pathlib import Path
import tempfile
import unittest

import agente
from ejecucion import config as configuracion
from ejecucion.cliente import Autorizacion, ClienteLive, ClienteLiveLectura, ClienteSandbox, PresupuestoGET
from ejecucion.ejecutor import Ejecutor
from ejecucion.flujo import ProcesadorFlujo, ReinicioDeFlujo
from ejecucion.modos import LIVE, LIVE_READ_ONLY, SANDBOX
from ejecucion.registro import Libro
from ejecucion.secretos import Secreto

from .plataforma_falsa import CLAVE_LIVE, CLAVE_LIVE_LECTURA, CLAVE_TEST, PlataformaFalsa, Reloj

CUENTA = "cta-prueba-0001"


def config_de(modo=SANDBOX, **extra):
    base = {"modo": modo, "cuenta_permitida": CUENTA}
    if modo in (LIVE, LIVE_READ_ONLY):
        base["nivel_declarado"] = 1
        base["vence_declarado_utc"] = "2027-02-10T00:00:00Z"     # el reloj de prueba arranca el 2027-01-15
    if modo == LIVE:
        base["live"] = {"habilitado": True, "habilitado_para_cuenta": CUENTA}
    base.update(extra)
    return configuracion.interpretar(base)


class Caso(unittest.TestCase):
    """Cada prueba tiene su reloj, su plataforma y su registro. Nada toca `resultados` ni `estado`."""

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(prefix="ascentlab-prueba-")
        self.addCleanup(carpeta.cleanup)
        self.estado = Path(carpeta.name)
        self.reloj = Reloj()
        self.eventos = []
        self.pausas = []

    def esperar(self, segundos):
        self.pausas.append(segundos)
        self.reloj.avanzar(segundos)

    def plataforma_de(self, modo=SANDBOX, **kw):
        if modo == SANDBOX:
            return PlataformaFalsa("test", self.reloj, cuenta=CUENTA, **kw)
        kw.setdefault("saldo", "5000")
        kw.setdefault("meta", "5250")
        kw.setdefault("piso", "4750")
        clave = CLAVE_LIVE_LECTURA if modo == LIVE_READ_ONLY else CLAVE_LIVE
        return PlataformaFalsa("live", self.reloj, cuenta=CUENTA, clave=clave, **kw)

    def cliente_de(self, modo, plataforma, autorizacion=None, clave=None):
        if modo == SANDBOX:
            return ClienteSandbox(Secreto(clave or CLAVE_TEST), plataforma, autorizacion,
                                  PresupuestoGET(ClienteSandbox.ENTORNO, self.reloj), self.reloj)
        if modo == LIVE_READ_ONLY:
            return ClienteLiveLectura(Secreto(clave or CLAVE_LIVE_LECTURA), plataforma,
                                      PresupuestoGET(ClienteLiveLectura.ENTORNO, self.reloj), self.reloj)
        return ClienteLive(Secreto(clave or CLAVE_LIVE), plataforma, autorizacion,
                           PresupuestoGET(ClienteLive.ENTORNO, self.reloj), self.reloj)

    def montar(self, modo=SANDBOX, plataforma=None, config=None, armado=True, iniciar=True,
               sesion="ses-prueba", **kw):
        self.modo = modo
        self.pf = plataforma or self.plataforma_de(modo, **kw)
        self.config = config or config_de(modo)
        self.aut = Autorizacion(modo, CUENTA, nivel=1 if modo == LIVE else None,
                                abrir=armado and modo != LIVE_READ_ONLY, reducir=modo != LIVE_READ_ONLY)
        self.cliente = self.cliente_de(modo, self.pf, self.aut)
        self.cliente.fijar_cuenta(CUENTA)
        self.libro = Libro.abrir(self.estado, self.cliente.entorno.nombre, CUENTA, self.reloj)
        self.addCleanup(self.libro.cerrar)
        self.ej = Ejecutor(modo, self.cliente, self.libro, self.config, self.aut, self.eventos.append,
                           self.reloj, sesion, self.esperar)
        self.flujo = ProcesadorFlujo(self.ej, self.libro, self.cliente.entorno, CUENTA, self.reloj)
        if iniciar:
            self.ej.iniciar()
        return self.ej

    def reiniciar(self, armado=True, sesion="ses-reinicio"):
        """Simula un proceso nuevo sobre el mismo registro durable."""
        self.libro.cerrar()
        self.eventos_previos = list(self.eventos)
        self.eventos.clear()
        self.aut = Autorizacion(self.modo, CUENTA, nivel=1 if self.modo == LIVE else None,
                                abrir=armado and self.modo == SANDBOX, reducir=self.modo != LIVE_READ_ONLY)
        self.cliente = self.cliente_de(self.modo, self.pf, self.aut)
        self.cliente.fijar_cuenta(CUENTA)
        self.libro = Libro.abrir(self.estado, self.cliente.entorno.nombre, CUENTA, self.reloj)
        self.addCleanup(self.libro.cerrar)
        self.ej = Ejecutor(self.modo, self.cliente, self.libro, self.config, self.aut, self.eventos.append,
                           self.reloj, sesion, self.esperar)
        self.flujo = ProcesadorFlujo(self.ej, self.libro, self.cliente.entorno, CUENTA, self.reloj)
        self.ej.iniciar()
        return self.ej

    # ── acciones ─────────────────────────────────────────────────────────────────────────
    def ventana(self):
        return int(self.reloj()) // 60 * 60

    def proponer(self, accion="LONG", mercado="BTCUSDT", stop=50, objetivo=100, candidatos=None):
        self.t0 = self.ventana()
        decision = agente.propuesta(accion, mercado, stop, objetivo, "Fundamento de prueba")
        return self.ej.proponer(decision, self.t0, "huella-de-prueba", candidatos)

    def entrar(self, **kw):
        """Propone y envía en la apertura siguiente, como hace la sesión."""
        p = self.proponer(**kw)
        self.reloj.t = self.t0 + 61
        return self.ej.ejecutar(p["id"])

    def entregar(self):
        """Entrega al procesador los frames que la plataforma encoló."""
        n = 0
        for frame in self.pf.drenar():
            try:
                self.flujo.procesar(frame)
            except ReinicioDeFlujo:
                self.reinicio_pedido = True
            n += 1
        return n

    def conectar(self, reanudado=False, nuevo_flujo=False):
        self.flujo.al_conectar(bool(self.flujo.consulta_de_reanudacion()))
        self.pf.saludo(reanudado, nuevo_flujo)
        return self.entregar()

    # ── consultas ────────────────────────────────────────────────────────────────────────
    def tipos(self, eventos=None):
        return [e["tipo"] for e in (self.eventos if eventos is None else eventos)]

    def de_tipo(self, tipo):
        return [e for e in self.eventos if e["tipo"] == tipo]

    def entradas_enviadas(self):
        return self.pf.enviadas("POST", "/v1/orders")

    def viva(self):
        return self.libro.intencion_viva()
