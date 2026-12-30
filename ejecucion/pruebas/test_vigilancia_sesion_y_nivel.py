"""Codex lento, sin cuota o panel cerrado: continúa la vigilancia independiente.
Cambio de nivel con igual ID, pausa y reinicio diario: sin rearme automático ni pérdida de
restricciones. Sesión sobre el contrato común: LOCAL conserva los fills simulados."""
from contextlib import redirect_stdout
from decimal import Decimal as D
from io import StringIO
import threading
import time
import unittest
from unittest.mock import patch

import agente
import piloto
from ejecucion import sesion
from ejecucion.contrato import AdaptadorLocal, AdaptadorPlataforma
from ejecucion.modos import LIVE, LOCAL, SANDBOX
from ejecucion.vigilancia import Vigilancia
from test_piloto import Canal, Modelo, Tiempo

from .base import CUENTA, Caso, config_de


class ContratoComun(unittest.TestCase):
    """El adaptador LOCAL es el motor de v0.3: mismo diario que `piloto.observar`."""

    def correr(self, funcion, n, demora=1):
        reloj = Tiempo()
        ws, eventos, modelo = Canal(reloj), [], Modelo(n, reloj, demora)
        with patch("datos.time.sleep", side_effect=reloj.avanzar), redirect_stdout(StringIO()):
            resumen = funcion(ws, modelo, eventos.append, n, reloj)
        return eventos, resumen, ws

    def test_local_reproduce_el_piloto_evento_por_evento(self):
        for n, demora in ((1, 1), (6, 1), (6, 47), (96, 1)):
            with self.subTest(n=n, demora=demora):
                viejo, r1, _ = self.correr(lambda ws, m, reg, n, r: piloto.observar(
                    ws, m, reg, n, r.ahora, r.avanzar), n, demora)
                nuevo, r2, ws = self.correr(lambda ws, m, reg, n, r: sesion.operar(
                    ws, m, reg, n, AdaptadorLocal(), r.ahora, r.avanzar), n, demora)
                self.assertEqual(nuevo, viejo)
                self.assertEqual(r2, r1)
                self.assertTrue(all(p["method"] in ("ping", "candles.history") for p in ws.pedidos))

    def test_local_no_tiene_cliente_ni_red(self):
        adaptador = AdaptadorLocal()
        self.assertEqual((adaptador.modo, adaptador.simulado), (LOCAL, True))
        self.assertFalse(hasattr(adaptador, "ej"))
        self.assertIsNone(adaptador.registrar(agente.propuesta("LONG", "BTCUSDT", 50, 100), 0, "h", ("BTCUSDT",)))

    def test_configuracion_de_consultas_invalida(self):
        reloj = Tiempo()
        self.assertRaises(ValueError, sesion.operar, None, Modelo(96, reloj), None, 6, AdaptadorLocal())


class ModeloDeGuion:
    """Doble de Codex: no consulta a nadie. Devuelve una secuencia fija."""

    def __init__(self, maximo, reloj, pasos, demora=1):
        self.maximo, self.modelo, self.usadas = maximo, "prueba", 0
        self.reloj, self.pasos, self.demora = reloj, list(pasos), demora
        self.contextos = []

    def __call__(self, contexto):
        self.usadas += 1
        self.contextos.append(contexto)
        self.reloj.avanzar(self.demora)
        paso = self.pasos.pop(0) if self.pasos else agente.propuesta()
        if isinstance(paso, Exception):
            raise paso
        return paso


class SesionExterna(Caso):
    def sesion(self, pasos, ciclos=6, demora=1, antes_de_abrir=None):
        self.reloj = Tiempo()
        self.reloj.t = None
        reloj = self.reloj

        class RelojDoble:                    # un solo reloj para la plataforma, el ejecutor y la sesión
            def __call__(self_inner):
                return float(reloj.seg)

            def avanzar(self_inner, s):
                reloj.seg += s

            @property
            def t(self_inner):
                return float(reloj.seg)

            @t.setter
            def t(self_inner, valor):
                reloj.seg = valor

        self.reloj = RelojDoble()
        self.montar()
        self.conectar()
        ws = Canal(reloj)
        modelo = ModeloDeGuion(ciclos, self.reloj, pasos, demora)
        adaptador = AdaptadorPlataforma(self.ej)
        original = adaptador.al_abrir

        def al_abrir(*a):
            if antes_de_abrir:
                antes_de_abrir()
            resultado = original(*a)
            self.entregar()
            return resultado

        adaptador.al_abrir = al_abrir
        with patch("datos.time.sleep", side_effect=self.reloj.avanzar), redirect_stdout(StringIO()):
            resumen = sesion.operar(ws, modelo, self.eventos.append, ciclos, adaptador,
                                    self.reloj, self.reloj.avanzar, ("BTCUSDT",))
        return resumen, modelo, ws

    def test_de_la_propuesta_al_cierre_por_decision_del_modelo(self):
        resumen, modelo, ws = self.sesion([agente.propuesta("LONG", "BTCUSDT", 50, 100, "Entrada de prueba"),
                                           agente.propuesta("CERRAR", motivo="Cierre de prueba")])
        self.assertEqual((resumen["estado"], resumen["modo"], resumen["operaciones_cerradas"]),
                         ("FIN_DE_PRUEBA", SANDBOX, 1))
        self.assertFalse(resumen["posicion_abierta"])
        comienzo = self.eventos[next(i for i, e in enumerate(self.eventos) if e["tipo"] == "COMIENZO")]
        self.assertEqual((comienzo["solo_simulacion"], comienzo["modo"]), (False, SANDBOX))
        decision = self.de_tipo("DECISION")[0]
        propuesta = self.de_tipo("EJ_PROPUESTA")[0]
        self.assertEqual(decision["propuesta_id"], propuesta["propuesta_id"])       # vínculo por identificador
        self.assertEqual(propuesta["contexto_sha256"], decision["contexto_sha256"])
        cadena = [e["tipo"] for e in self.eventos if e["tipo"] in (
            "DECISION", "EJ_PROPUESTA", "EJ_ENVIO", "EJ_ACEPTACION", "EJ_FILL_TOTAL", "EJ_PROTECCION", "EJ_CIERRE")]
        self.assertEqual(cadena[:6], ["EJ_PROPUESTA", "DECISION", "EJ_ENVIO", "EJ_ACEPTACION", "EJ_FILL_TOTAL",
                                      "EJ_PROTECCION"])
        self.assertEqual(self.de_tipo("EJ_CIERRE")[-1]["motivo"], "MODELO")
        self.assertNotIn("ENTRADA", self.tipos())                                    # ningún fill simulado
        self.assertNotIn("SALIDA", self.tipos())
        # El modelo vio la posición de la plataforma y no recibió nada parecido a una clave.
        self.assertIsNone(modelo.contextos[0]["cuenta"]["posicion"])
        self.assertEqual(modelo.contextos[1]["cuenta"]["posicion"]["mercado"], "BTCUSDT")
        self.assertNotIn("fp_", str(modelo.contextos))
        self.assertEqual(modelo.contextos[0]["cuenta"]["equity"], "5000.00")         # referencia Ascent
        self.assertEqual(modelo.contextos[0]["cuenta"]["riesgo_tope_usd"], "10")
        self.assertTrue(all(p["method"] in ("ping", "candles.history") for p in ws.pedidos))
        envio = self.entradas_enviadas()[0]
        self.assertEqual(int(envio["t"]) % 60, 0)                                    # enviada en la apertura prevista

    def test_solo_lectura_y_esperar_no_envian(self):
        resumen, modelo, _ = self.sesion([agente.propuesta("LONG", "BTCUSDT", 50, 100)], ciclos=1)
        self.assertEqual(resumen["estado"], "IA_VERIFICADA")
        self.assertTrue(self.de_tipo("DECISION")[0]["solo_lectura"])
        self.assertEqual(self.pf.escrituras(), [])
        self.assertNotIn("EJ_PROPUESTA", self.tipos())
        self.setUp()
        resumen, _, _ = self.sesion([agente.propuesta()] * 6)
        self.assertEqual(self.pf.escrituras(), [])
        self.assertEqual(resumen["operaciones_cerradas"], 0)

    def test_propuesta_tardia_se_descarta_sin_enviar(self):
        self.sesion([agente.propuesta("LONG", "BTCUSDT", 50, 100)], demora=47)
        self.assertEqual(self.tipos().count("DESCARTADA"), 6)
        self.assertEqual(self.pf.escrituras(), [])
        self.assertEqual(self.libro.propuesta(self.de_tipo("EJ_PROPUESTA")[0]["propuesta_id"])["estado"], "VENCIDA")

    def test_veto_queda_registrado_y_la_sesion_sigue(self):
        self.sesion([agente.propuesta("LONG", "BTCUSDT", 50, 100)],
                    antes_de_abrir=lambda: self.ej.pausar_entradas())
        veto = self.de_tipo("EJ_VETO")[0]
        self.assertIn("PAUSA_OPERADOR", veto["motivo"])
        self.assertEqual(self.pf.escrituras(), [])
        self.assertEqual(self.eventos[-1]["tipo"], "RESUMEN")

    def test_codex_sin_cuota_suspende_entradas_y_no_reintenta(self):
        resumen, modelo, _ = self.sesion([agente.propuesta("LONG", "BTCUSDT", 50, 100, "Entrada"),
                                          agente.ErrorCodex("Límite de uso de Codex. Consultá /status.")])
        self.assertEqual(modelo.usadas, 2)                              # no hubo más consultas después del error
        self.assertIn("SIN_MODELO", self.libro.bloqueos())
        self.assertIn("ERROR_CODEX", self.tipos())
        self.assertEqual(self.de_tipo("EJ_MODELO")[0]["estado"], "NO_DISPONIBLE")
        self.assertTrue(resumen["posicion_abierta"])                    # la posición sigue, con sus protecciones
        self.assertEqual(self.viva()["estado"], "PROTEGIDA")
        self.assertTrue(self.ej.estado()["cobertura"]["completa"])
        self.assertEqual(self.pf.enviadas("DELETE"), [])
        self.assertEqual(resumen["estado"], "FIN_DE_PRUEBA")            # la sesión siguió vigilando hasta el final
        final = self.ej.informe_final()
        self.assertEqual(final["posicion"]["mercado"], "BTCUSDT")
        self.assertIn("Queda exposición", self.de_tipo("EJ_FIN_SESION")[0]["nota"])


class VigilanciaIndependiente(Caso):
    def test_con_codex_colgado_la_emergencia_actua_igual(self):
        """El hilo de vigilancia restablece la protección mientras el modelo sigue sin responder."""
        self.montar()
        self.conectar()
        self.pf.sin_salidas = True
        self.entrar()
        self.entregar()
        self.assertEqual(self.viva()["estado"], "LLENA")
        vigilancia = Vigilancia(self.ej, periodo=0.01).iniciar()
        self.addCleanup(vigilancia.detener)
        soltar = threading.Event()
        termino = []

        def codex_lento():
            soltar.wait(10)                                             # una inferencia que no vuelve
            termino.append(True)

        hilo = threading.Thread(target=codex_lento, daemon=True)
        hilo.start()
        self.reloj.avanzar(9)                                           # pasa la gracia de las salidas nativas
        limite = time.time() + 5
        while time.time() < limite and self.viva()["estado"] != "PROTEGIDA":
            time.sleep(0.01)
        self.assertEqual(self.viva()["estado"], "PROTEGIDA")
        self.assertEqual(termino, [])                                   # Codex todavía no respondió
        self.assertEqual(len(self.pf.enviadas("PUT", "/v1/positions/")), 1)
        self.assertTrue(vigilancia.viva)
        soltar.set()
        hilo.join(2)

    def test_un_error_en_un_paso_no_detiene_la_vigilancia(self):
        self.montar()
        vigilancia = Vigilancia(self.ej)
        original = self.ej.tick
        self.ej.tick = lambda: (_ for _ in ()).throw(RuntimeError("falla inesperada"))
        vigilancia.paso()
        self.ej.tick = original
        vigilancia.paso()
        self.assertEqual((vigilancia.pasos, vigilancia.errores), (2, ["RuntimeError"]))

    def test_sin_panel_el_diario_roto_no_detiene_nada(self):
        """El panel solo lee el diario. Si el diario falla, la ejecución y la vigilancia siguen."""
        self.montar()
        self.conectar()

        def diario_roto(evento):
            raise OSError("disco lleno")

        self.ej._diario = diario_roto
        self.assertEqual(self.entrar()["estado"], "ACEPTADA")
        self.entregar()
        self.assertEqual(self.viva()["estado"], "PROTEGIDA")
        self.assertIn("EJ_PROTECCION", [e["tipo"] for e in self.libro.eventos()])   # queda en el registro durable

    def test_control_de_riesgo_con_equity_de_la_plataforma(self):
        self.montar()
        self.conectar()
        self.entrar(stop=4000, objetivo=4500)                          # stop lejano: manda el corte interno
        self.entregar()
        self.ej.tick()
        self.assertEqual(self.viva()["estado"], "PROTEGIDA")
        cantidad = D(self.viva()["llenado"])
        caida = D("31") / cantidad                                     # pérdida flotante mayor al corte diario
        self.pf.fijar_precio("binance|BTCUSDT", D("100000") - caida)
        self.assertIsNotNone(self.ej.al_marca("BTCUSDT", D("100000") - caida))
        self.entregar()
        cierre = self.de_tipo("EJ_CIERRE")[-1]
        self.assertEqual((cierre["estado"], cierre["motivo"]), ("CONFIRMADO", "CORTE_DIA"))
        self.assertIn("PAUSA_DIARIA", self.libro.bloqueos())
        self.assertEqual(self.de_tipo("EJ_RIESGO")[-1]["motivo"], "CORTE_DIA")


class NivelPausaYDia(Caso):
    def perder(self, veces):
        for _ in range(veces):
            self.reloj.avanzar(120)
            self.assertEqual(self.entrar()["estado"], "ACEPTADA")
            self.entregar()
            self.pf.disparar("stop_loss")
            self.entregar()

    def test_cambio_de_nivel_con_el_mismo_id_desarma_y_no_rearma(self):
        self.montar(LIVE)
        self.conectar()
        self.assertEqual((self.ej.nivel, self.ej.estado()["estado"]), (1, "ARMADO"))
        self.pf.cambiar_nivel("5400")                                   # mismo ID, saldo reiniciado, meta del nivel 2
        self.entregar()
        self.assertFalse(self.aut.abrir)
        self.assertTrue(self.libro.bloqueos()["TRANSICION_NIVEL"]["persistente"])
        self.assertIn("EJ_NIVEL", self.tipos())
        self.assertEqual(self.entrar()["estado"], "VETADA")
        self.assertEqual(self.pf.escrituras(), [])
        self.assertEqual(self.pf.cuenta["id"], CUENTA)
        # Ni el reinicio, ni el día nuevo, ni levantar el bloqueo vuelven a armar.
        self.reiniciar()
        self.assertFalse(self.aut.abrir)
        self.assertIn("TRANSICION_NIVEL", self.libro.bloqueos())
        self.reloj.avanzar(86400)
        self.ej.tick()
        self.assertIn("TRANSICION_NIVEL", self.libro.bloqueos())
        self.ej.levantar(["TRANSICION_NIVEL"])
        self.assertIn("NIVEL_INCIERTO", self.libro.bloqueos())          # se declaró nivel 1 y la cuenta está en el 2
        self.assertFalse(self.aut.abrir)
        self.assertEqual(self.entrar()["estado"], "VETADA")
        self.assertEqual(self.pf.escrituras(), [])

    def test_cuenta_que_pasa_o_falla_tambien_desarma(self):
        for estado in ("passed", "failed", "closed"):
            with self.subTest(estado=estado):
                self.setUp()
                self.montar(LIVE)
                self.conectar()
                self.pf.cambiar_nivel("5250", saldo="5000", estado=estado)
                self.entregar()
                self.assertFalse(self.aut.abrir)
                self.assertTrue({"TRANSICION_NIVEL", "CUENTA_INACTIVA"} <= set(self.libro.bloqueos()))
                self.doCleanups()

    def test_meta_del_nivel_4_avisa_al_titular_y_no_decide(self):
        self.montar(LIVE, meta="5750", config=config_de(LIVE, nivel_declarado=4))
        self.conectar()
        self.assertEqual(self.ej.nivel, 4)
        self.pf.cuenta["balance"] = D("5760")
        self.pf._frame("account", "updated", changes=["balance"], account=self.pf._cuenta_de_flujo())
        self.entregar()
        aviso = self.de_tipo("EJ_META_NIVEL_4")
        self.assertEqual(len(aviso), 1)
        self.assertIn("decisión de cobro", aviso[0]["aviso"])
        self.assertTrue(self.libro.bloqueos()["META_ALCANZADA"]["persistente"])
        self.assertEqual(self.pf.escrituras(), [])                      # nada de Climb, Cash Out ni cobros
        self.assertEqual(self.entrar()["estado"], "VETADA")

    def test_tres_perdidas_pausan_y_el_reinicio_no_borra_la_racha(self):
        self.montar()
        self.conectar()
        self.perder(2)
        self.assertEqual(self.ej.control.estado()["racha"], 2)
        self.reiniciar()
        self.conectar(nuevo_flujo=True)
        self.assertEqual(self.ej.control.estado()["racha"], 2)          # persistió
        self.perder(1)
        estado = self.ej.control.estado()
        self.assertEqual((estado["racha"], estado["pausa"]), (3, True))
        self.assertIn("PAUSA_DIARIA", self.libro.bloqueos())
        self.reloj.avanzar(120)
        self.assertEqual(self.entrar()["estado"], "VETADA")
        base = estado["base_dia"]
        self.reiniciar()
        self.assertEqual(self.ej.control.estado()["base_dia"], base)    # el saldo inicial del día no se recalcula
        self.assertIn("PAUSA_DIARIA", self.libro.bloqueos())
        self.assertEqual(len(self.entradas_enviadas()), 3)

    def test_el_dia_nuevo_levanta_la_pausa_diaria_y_nada_mas(self):
        self.montar()
        self.conectar()
        self.perder(3)
        self.ej.pausar_entradas()
        self.assertEqual(set(self.libro.bloqueos()), {"PAUSA_DIARIA", "PAUSA_OPERADOR"})
        self.reloj.avanzar(86400)
        self.ej.tick()
        estado = self.ej.control.estado()
        self.assertEqual((estado["racha"], estado["pausa"]), (0, False))
        self.assertEqual(set(self.libro.bloqueos()), {"PAUSA_OPERADOR"})   # la pausa del operador sigue
        self.assertEqual(self.de_tipo("EJ_RIESGO")[-1]["motivo"], "DIA_NUEVO")
        self.assertLess(estado["base_dia"], 5000)                        # base del día: la equity conciliada
        self.reloj.avanzar(120)
        self.assertEqual(self.entrar()["estado"], "VETADA")

    def test_corte_preventivo_persiste_y_no_se_levanta_solo(self):
        self.montar()
        self.conectar()
        self.libro.guardar_riesgo(punto_partida="100220", base_dia="4780")   # la referencia queda en 4.780
        self.ej.conciliar("prueba")
        self.assertEqual(self.ej.eq_ref(), 4780)
        self.entrar()
        self.entregar()
        self.assertLessEqual(D(self.viva()["riesgo"]), 5)               # manda la reserva sobre el piso
        self.pf.disparar("stop_loss", precio="99200")                   # salto: el stop no garantiza el precio
        self.entregar()
        self.assertTrue(self.ej.control.estado()["corte"])
        self.assertTrue(self.libro.bloqueos()["CORTE_INTERNO"]["persistente"])
        self.reloj.avanzar(86400)
        self.ej.tick()
        self.reiniciar()
        self.assertIn("CORTE_INTERNO", self.libro.bloqueos())
        self.assertEqual(self.entrar()["estado"], "VETADA")


if __name__ == "__main__":
    unittest.main()
