"""Genera diarios de ejecución (eventos EJ_*) con el ejecutor real y el doble de plataforma.

Sin red, sin claves y sin Codex. Los diarios son FICTICIOS: sirven para probar
el panel y para la demostración. Uso, desde la carpeta de AscentLab:

    py -3 -B panel\\herramientas\\generar_escenario_ejecucion.py
"""
from contextlib import redirect_stdout
from decimal import Decimal as D
from io import StringIO
import json
from pathlib import Path
import sys
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

import agente                                                    # noqa: E402
from ejecucion import sesion                                     # noqa: E402
from ejecucion.contrato import AdaptadorPlataforma               # noqa: E402
from ejecucion.diario import DiarioSeguro                        # noqa: E402
from ejecucion.modos import LIVE, SANDBOX                        # noqa: E402
from ejecucion.pruebas.base import CUENTA, Caso, config_de       # noqa: E402
from test_piloto import Canal, Tiempo                            # noqa: E402

ESCENARIOS = RAIZ / "panel" / "web" / "src" / "pruebas" / "escenarios"
DEMO = RAIZ / "panel" / "demo"


class Guion:
    def __init__(self, maximo, reloj, pasos):
        self.maximo, self.modelo, self.usadas, self.reloj, self.pasos = maximo, "demo-ficticia", 0, reloj, list(pasos)

    def __call__(self, contexto):
        self.usadas += 1
        self.reloj.avanzar(7)
        return self.pasos.pop(0) if self.pasos else agente.propuesta(motivo="Sin señal clara en la ventana")


class Generador(Caso):
    def runTest(self):
        pass

    def reloj_compartido(self, inicio):
        tiempo = Tiempo()
        tiempo.seg = inicio

        class Reloj:
            def __call__(self):
                return float(tiempo.seg)

            def avanzar(self, s):
                tiempo.seg += s

            t = property(lambda self: float(tiempo.seg), lambda self, v: setattr(tiempo, "seg", v))

        self.reloj = Reloj()
        return tiempo

    def diario(self):
        lineas = []
        self.eventos = lineas
        return DiarioSeguro(lineas.append, None), lineas

    def sesion_sandbox(self):
        """Propuesta → envío → fill → protección → cierre por decisión; luego un veto por pausa."""
        tiempo = self.reloj_compartido(1798804812)                # 2027-01-01, fecha ficticia
        escribir, lineas = self.diario()
        self.montar(SANDBOX)
        self.ej._diario = escribir
        self.conectar()
        adaptador = AdaptadorPlataforma(self.ej)
        original, llamadas = adaptador.al_abrir, []

        def al_abrir(*a):
            llamadas.append(1)
            if len(llamadas) == 3:
                self.ej.pausar_entradas("consola de operador")
            resultado = original(*a)
            self.entregar()
            return resultado

        adaptador.al_abrir = al_abrir
        pasos = [agente.propuesta("LONG", "BTCUSDT", 50, 100, "Máximos y mínimos ascendentes en las últimas velas. "
                                  "Se invalida si pierde el mínimo previo."),
                 agente.propuesta("CERRAR", motivo="El impulso se agotó cerca del objetivo."),
                 agente.propuesta("SHORT", "BTCUSDT", 40, 90, "Rechazo en el máximo de la ventana.")]
        with patch("datos.time.sleep", side_effect=self.reloj.avanzar), redirect_stdout(StringIO()):
            sesion.operar(Canal(tiempo), Guion(6, self.reloj, pasos), escribir, 6, adaptador,
                          self.reloj, self.reloj.avanzar, ("BTCUSDT",))
        self.ej.informe_final()
        return lineas

    def incidente(self):
        """Protección faltante, restablecimiento, y un cierre que no se pudo confirmar."""
        self.reloj_compartido(1798804812)
        escribir, lineas = self.diario()
        self.montar(SANDBOX)
        self.ej._diario = escribir
        self.conectar()
        self.pf.sin_salidas = True
        self.entrar()
        self.entregar()
        self.reloj.avanzar(9)
        self.ej.tick()
        self.entregar()
        for _ in range(3):
            self.pf.fallar("POST", "/v1/positions/", "http", estado=503)
        self.reloj.avanzar(30)
        self.ej.cerrar_y_bloquear("sandbox", CUENTA, "consola de operador", intentos=1)
        self.ej.informe_final()
        return lineas

    def meta_nivel_4(self):
        """Live de solo ejemplo: se alcanza la meta del nivel 4 y el panel avisa al titular."""
        self.reloj_compartido(1798804812)
        escribir, lineas = self.diario()
        self.montar(LIVE, meta="5750", config=config_de(LIVE, nivel_declarado=4,
                                                         vence_declarado_utc="2027-01-25T00:00:00Z"))
        self.ej._diario = escribir
        self.conectar()
        self.reloj.avanzar(60)
        self.pf.cuenta["balance"] = D("5761.40")
        self.pf._frame("account", "updated", changes=["balance"], account=self.pf._cuenta_de_flujo())
        self.entregar()
        self.ej.tick()
        self.ej.informe_final()
        return lineas


def escribir(ruta, lineas):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in lineas), encoding="utf-8", newline="\n")
    print(f"{len(lineas):4d} eventos  {ruta.relative_to(RAIZ)}")


def main():
    for nombre, metodo, demo in (("ejecucion-sandbox", "sesion_sandbox", "demo-ejecucion-sandbox"),
                                 ("ejecucion-incidente", "incidente", "demo-ejecucion-incidente"),
                                 ("ejecucion-meta-nivel-4", "meta_nivel_4", None)):
        g = Generador()
        g.setUp()
        try:
            lineas = getattr(g, metodo)()
        finally:
            g.doCleanups()
        texto = json.dumps(lineas, ensure_ascii=False)
        assert "FICTICIA" not in texto and CUENTA not in texto, "El escenario no puede llevar claves ni la cuenta"
        escribir(ESCENARIOS / f"{nombre}.jsonl", lineas)
        if demo:
            escribir(DEMO / demo / "diario.jsonl", lineas)


if __name__ == "__main__":
    main()
