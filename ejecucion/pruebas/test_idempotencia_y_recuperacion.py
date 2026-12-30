"""Doble clic, dos procesos o misma decisión repetida: una intención y como máximo una apertura.
Timeout después de aceptar y reinicio antes del acuse: se recupera la orden existente sin duplicarla."""
import sqlite3
import unittest

from ejecucion.arranque import candado_de, hay_ejecutor_activo
from ejecucion.candado import Candado
from ejecucion.errores import CandadoOcupado, EntradaBloqueada
from ejecucion.formato import canonico, huella, leer_json
from ejecucion.modos import SANDBOX
from ejecucion.registro import Libro

from .base import CUENTA, Caso


class UnaSolaApertura(Caso):
    def test_doble_clic_envia_una_sola_vez(self):
        self.montar()
        p = self.proponer()
        self.reloj.t = self.t0 + 61
        primero = self.ej.ejecutar(p["id"])
        segundo = self.ej.ejecutar(p["id"])
        tercero = self.ej.ejecutar(p["id"])
        self.assertEqual(len(self.entradas_enviadas()), 1)
        self.assertEqual(primero["client_order_id"], segundo["client_order_id"])
        self.assertEqual(tercero["intencion_id"], primero["intencion_id"])
        self.assertEqual(len(self.libro.intenciones()), 1)
        self.assertEqual(self.tipos().count("EJ_ENVIO"), 1)

    def test_la_misma_decision_repetida_es_la_misma_propuesta(self):
        self.montar()
        a = self.proponer()
        b = self.proponer()
        self.assertEqual(a["id"], b["id"])
        self.assertEqual(self.tipos().count("EJ_PROPUESTA"), 1)
        self.reloj.t = self.t0 + 61
        self.ej.ejecutar(a["id"])
        self.ej.ejecutar(b["id"])
        self.assertEqual(len(self.entradas_enviadas()), 1)

    def test_con_posicion_no_se_abre_en_ningun_mercado(self):
        self.montar()
        self.conectar()
        self.assertEqual(self.entrar()["estado"], "ACEPTADA")
        self.entregar()
        self.assertEqual(self.viva()["estado"], "PROTEGIDA")
        for accion, mercado in (("LONG", "NAS100"), ("SHORT", "BTCUSDT"), ("LONG", "BTCUSDT")):
            self.reloj.avanzar(120)                       # otra ventana, otra decisión
            resultado = self.entrar(accion=accion, mercado=mercado)
            self.assertEqual(resultado["estado"], "VETADA")
            self.assertIn("ya existe una posición", resultado["motivo"])
        self.assertEqual(len(self.entradas_enviadas()), 1)   # sin piramidación ni reversión
        self.assertEqual(len(self.pf.posiciones), 1)

    def test_con_entrada_pendiente_tampoco(self):
        self.montar()
        self.pf.llenado_inmediato = False
        self.assertEqual(self.entrar()["estado"], "ACEPTADA")
        self.reloj.avanzar(120)
        self.assertEqual(self.entrar(mercado="NAS100")["estado"], "VETADA")
        self.assertEqual(len(self.entradas_enviadas()), 1)
        self.assertEqual(self.ej.estado()["orden_pendiente"]["estado"], "ACEPTADA")

    def test_el_registro_impide_dos_intenciones_vivas(self):
        self.montar()
        self.entrar()
        self.reloj.avanzar(120)
        otra = self.proponer(mercado="NAS100")
        datos = dict(mercado="NAS100", market_id="composite|XYZ100", lado="buy", cantidad="1", esperado="1",
                     stop="1", objetivo="2", riesgo="1", vigente_hasta=self.reloj() + 100)
        with self.assertRaises(EntradaBloqueada):
            self.libro.crear_intencion(otra["id"], datos, "/v1/orders", lambda cid: {"client_order_id": cid})
        # Aunque alguien saltee los controles del programa, el índice único de la base lo rechaza.
        with self.assertRaises(sqlite3.IntegrityError):
            self.libro._c.execute(
                "INSERT INTO intenciones(id, propuesta_id, estado, viva, client_order_id, creada, actualizada)"
                " VALUES('x', ?, 'PREPARADA', 1, 'cid-x', 0, 0)", (otra["id"],))
        self.assertEqual(len(self.libro.intenciones()), 1)

    def test_dos_procesos_no_operan_la_misma_cuenta(self):
        primero = candado_de(self.estado, "sandbox", CUENTA).tomar()
        self.addCleanup(primero.soltar)
        self.assertTrue(hay_ejecutor_activo(self.estado, "sandbox", CUENTA))
        self.assertRaises(CandadoOcupado, candado_de(self.estado, "sandbox", CUENTA).tomar)
        self.assertFalse(hay_ejecutor_activo(self.estado, "live", CUENTA))      # otro entorno, otro candado
        self.assertFalse(hay_ejecutor_activo(self.estado, "sandbox", "cta-otra"))
        primero.soltar()
        with Candado(primero.ruta) as segundo:
            self.assertTrue(segundo.tomado)

    def test_dos_instancias_sobre_el_mismo_registro(self):
        """Si dos procesos llegaran a correr, la base deja pasar una sola entrada."""
        self.montar()
        p = self.proponer()
        self.reloj.t = self.t0 + 61
        otro = Libro.abrir(self.estado, "sandbox", CUENTA, self.reloj)
        self.addCleanup(otro.cerrar)
        self.assertEqual(self.ej.ejecutar(p["id"])["estado"], "ACEPTADA")
        datos = dict(mercado="BTCUSDT", market_id="binance|BTCUSDT", lado="buy", cantidad="1", esperado="1",
                     stop="1", objetivo="2", riesgo="1", vigente_hasta=self.reloj() + 100)
        with self.assertRaises(EntradaBloqueada):
            otro.crear_intencion(p["id"], datos, "/v1/orders", lambda cid: {"client_order_id": cid})
        self.assertEqual(len(self.entradas_enviadas()), 1)

    def test_la_intencion_se_guarda_antes_de_enviar(self):
        self.montar()
        vistos = []
        original = self.pf.enviar

        def espia(metodo, host, ruta, cabeceras, cuerpo=None, timeout=15):
            if metodo == "POST":
                lector = sqlite3.connect(str(self.libro.ruta))
                fila = lector.execute("SELECT estado, idempotency_key, client_order_id, cuerpo, metodo, ruta, cuenta"
                                      " FROM operaciones WHERE clase = 'ENTRADA'").fetchone()
                lector.close()
                vistos.append((fila, cabeceras.get("Idempotency-Key"), cuerpo.decode()))
            return original(metodo, host, ruta, cabeceras, cuerpo, timeout)

        self.pf.enviar = espia
        self.entrar()
        (fila, clave, cuerpo), = vistos
        self.assertEqual(fila[0], "ENVIADA")                # ya estaba confirmada en disco al salir
        self.assertEqual((fila[1], fila[3]), (clave, cuerpo))
        self.assertEqual((fila[4], fila[5], fila[6]), ("POST", "/v1/orders", CUENTA))
        self.assertEqual(leer_json(cuerpo)["client_order_id"], fila[2])
        self.assertNotIn("fp_test_", cuerpo)
        op = self.libro.operaciones(clase="ENTRADA")[0]
        self.assertEqual(op["cuerpo_sha256"], huella(cuerpo))
        self.assertEqual(canonico(leer_json(cuerpo)), cuerpo)


class RespuestaIncierta(Caso):
    def test_timeout_despues_de_aceptar_recupera_sin_duplicar(self):
        self.montar()
        self.pf.llenado_inmediato = False
        self.pf.fallar("POST", "/v1/orders", "perder")
        resultado = self.entrar()
        self.assertEqual(len(self.entradas_enviadas()), 1)
        self.assertEqual(resultado["estado"], "ACEPTADA")            # hallada por client_order_id
        self.assertIn("EJ_INCIERTA", self.tipos())
        self.assertIn("EJ_RECUPERADA", self.tipos())
        busquedas = [s for s in self.pf.enviadas("GET", "/v1/orders") if "client_order_id" in s["consulta"]]
        self.assertEqual(busquedas[0]["consulta"]["client_order_id"], resultado["client_order_id"])
        self.assertEqual(len(self.pf.ordenes), 1)
        self.assertNotIn("RESPUESTA_INCIERTA", self.libro.bloqueos())

    def test_reinicio_antes_del_acuse_recupera_la_orden_existente(self):
        self.montar()
        self.pf.fallar("POST", "/v1/orders", "perder")
        self.pf.fallar("GET", "/v1/orders", "silencio")              # tampoco se pudo buscar antes de caer
        resultado = self.entrar()
        self.assertEqual(resultado["estado"], "INCIERTA")
        self.assertIn("RESPUESTA_INCIERTA", self.libro.bloqueos())
        cid = resultado["client_order_id"]
        # El proceso muere acá. La plataforma sí creó y ejecutó la orden.
        self.assertEqual(len(self.pf.posiciones), 1)
        self.reiniciar()
        i = self.viva()
        self.assertEqual((i["client_order_id"], i["estado"]), (cid, "PROTEGIDA"))
        self.assertEqual(len(self.entradas_enviadas()), 1)            # ninguna orden nueva
        self.assertEqual(len(self.pf.posiciones), 1)
        self.assertIn("EJ_RECUPERADA", self.tipos())
        self.assertNotIn("RESPUESTA_INCIERTA", self.libro.bloqueos())
        self.assertEqual(self.entrar(mercado="NAS100")["estado"], "VETADA")   # sigue habiendo una posición

    def test_caida_entre_guardar_y_enviar_no_deja_orden_ni_reenvio(self):
        self.montar()
        original = self.pf.enviar

        def muere(metodo, *a, **k):
            if metodo == "POST":
                raise KeyboardInterrupt                               # el proceso termina antes de enviar
            return original(metodo, *a, **k)

        self.pf.enviar = muere
        self.assertRaises(KeyboardInterrupt, self.entrar)
        self.pf.enviar = original
        self.assertEqual(self.viva()["estado"], "ENVIADA")
        self.reloj.avanzar(120)
        self.reiniciar()
        # Marcada como enviada pero sin rastro en la plataforma: se busca, no se reenvía.
        self.assertEqual(self.entradas_enviadas(), [])
        self.assertEqual(self.pf.ordenes, {})
        self.assertIsNone(self.viva())
        self.assertEqual(self.libro.ultima_intencion()["estado"], "SIN_EFECTO")
        self.assertIn("EJ_SIN_EFECTO", self.tipos())

    def test_respuesta_incierta_no_se_resuelve_con_una_entrada_nueva(self):
        self.montar()
        self.pf.fallar("POST", "/v1/orders", "silencio")              # la plataforma nunca la procesó
        resultado = self.entrar()
        self.assertEqual(resultado["estado"], "INCIERTA")
        for _ in range(6):                                            # todavía dentro del plazo: sigue bloqueada
            self.reloj.avanzar(5)
            self.ej.tick()
        self.assertEqual(self.viva()["estado"], "INCIERTA")
        self.assertEqual(self.entrar(mercado="NAS100")["estado"], "VETADA")
        self.reloj.avanzar(60)
        self.ej.tick()                                                # venció: se confirma que no existe
        self.assertIsNone(self.viva())
        self.assertEqual(self.libro.ultima_intencion()["estado"], "SIN_EFECTO")
        self.assertEqual(len(self.entradas_enviadas()), 1)            # la original; nunca se reenvió
        self.assertEqual(self.pf.ordenes, {})
        self.assertEqual(self.libro.bloqueos(), {})

    def test_sin_red_para_buscar_sigue_bloqueado(self):
        self.montar()
        self.pf.fallar("POST", "/v1/orders", "perder")
        for _ in range(8):
            self.pf.fallar("GET", "/v1/orders", "caer")
        self.assertEqual(self.entrar()["estado"], "INCIERTA")
        self.reloj.avanzar(200)
        self.ej.tick()
        self.assertEqual(self.viva()["estado"], "INCIERTA")           # sin certeza no se da por inexistente
        self.assertIn("RESPUESTA_INCIERTA", self.libro.bloqueos())
        self.assertEqual(len(self.entradas_enviadas()), 1)

    def test_respuesta_parcial_y_error_5xx_son_inciertos(self):
        for falla in (dict(accion="parcial"), dict(accion="http", estado=503)):
            with self.subTest(falla=falla):
                self.setUp()
                self.montar()
                self.pf.fallar("POST", "/v1/orders", **falla)
                resultado = self.entrar()
                self.assertIn("EJ_INCIERTA", self.tipos())
                self.assertEqual(len(self.entradas_enviadas()), 1)
                if falla["accion"] == "parcial":                      # la orden existía: se recupera
                    self.assertEqual(resultado["estado"], "PROTEGIDA")
                    self.assertEqual(self.libro.bloqueos(), {})
                else:                                                 # no existía: queda incierta, sin reenvío
                    self.assertEqual(resultado["estado"], "INCIERTA")
                self.doCleanups()

    def test_conflicto_409_busca_la_orden_y_no_crea_otra(self):
        self.montar()
        self.pf.fallar("POST", "/v1/orders", "http", estado=409, codigo="client_order_id_conflict")
        resultado = self.entrar()
        self.assertEqual(resultado["estado"], "INCIERTA")
        self.assertEqual(len(self.entradas_enviadas()), 1)
        self.assertTrue([s for s in self.pf.enviadas("GET", "/v1/orders") if "client_order_id" in s["consulta"]])

    def test_rechazos_definitivos_no_dejan_intencion_viva(self):
        casos = (dict(estado=422, codigo="insufficient_margin", extra={"rule_id": "margin", "order_id": "ord-x"}),
                 dict(estado=429, codigo="rate_limited", cabeceras={"retry-after": "7"}),
                 dict(estado=400, codigo="invalid_order"), dict(estado=404, codigo="account_not_found"))
        for caso in casos:
            with self.subTest(caso=caso["codigo"]):
                self.setUp()
                self.montar()
                self.pf.fallar("POST", "/v1/orders", "http", **caso)
                resultado = self.entrar()
                self.assertEqual(resultado["estado"], "RECHAZADA")
                self.assertIsNone(self.viva())
                self.assertEqual(len(self.entradas_enviadas()), 1)    # un límite o un rechazo no se reintenta
                veto = self.de_tipo("EJ_VETO")[-1]
                self.assertEqual((veto["etapa"], veto["codigo"], veto["http"]),
                                 ("plataforma", caso["codigo"], caso["estado"]))
                if caso["estado"] == 429:
                    self.assertEqual(veto["retry_after"], 7)
                if caso["estado"] == 422:
                    self.assertEqual((veto["rule_id"], veto["order_id"]), ("margin", "ord-x"))
                self.doCleanups()

    def test_credencial_rechazada_bloquea_hasta_que_intervenga_el_operador(self):
        self.montar()
        self.pf.fallar("POST", "/v1/orders", "http", estado=403, codigo="insufficient_scope")
        self.assertEqual(self.entrar()["estado"], "RECHAZADA")
        self.assertTrue(self.libro.bloqueos()["CREDENCIAL"]["persistente"])
        self.reloj.avanzar(120)
        self.assertEqual(self.entrar(mercado="NAS100")["estado"], "VETADA")
        self.assertEqual(len(self.entradas_enviadas()), 1)

    def test_corte_antes_de_enviar_es_definitivo(self):
        self.montar()
        self.pf.fallar("POST", "/v1/orders", "caer")
        resultado = self.entrar()
        self.assertEqual(resultado["estado"], "SIN_EFECTO")
        self.assertIsNone(self.viva())
        self.assertEqual(self.pf.ordenes, {})
        self.assertEqual(self.de_tipo("EJ_VETO")[-1]["etapa"], "transporte")

    def test_redireccion_no_se_sigue(self):
        self.montar()
        self.pf.fallar("POST", "/v1/orders", "redirigir")
        resultado = self.entrar()
        self.assertEqual(resultado["estado"], "SIN_EFECTO")
        self.assertTrue(self.libro.bloqueos()["DESTINO"]["persistente"])
        self.assertTrue(all(s["host"] == self.pf.host for s in self.pf.solicitudes))
        self.assertEqual(len(self.entradas_enviadas()), 1)

    def test_aceptacion_no_es_ejecucion(self):
        self.montar()
        self.pf.llenado_inmediato = False
        self.conectar()
        resultado = self.entrar()
        self.entregar()
        self.assertEqual(resultado["estado"], "ACEPTADA")
        self.assertEqual(self.de_tipo("EJ_ACEPTACION")[0]["estado_plataforma"], "pending")
        self.assertNotIn("EJ_FILL_TOTAL", self.tipos())
        self.assertIsNone(self.ej.estado()["posicion"])
        self.assertEqual(self.ej.estado()["orden_pendiente"]["estado"], "ACEPTADA")
        self.pf.avanzar()
        self.entregar()
        self.assertEqual(self.viva()["estado"], "PROTEGIDA")
        orden = [e["tipo"] for e in self.eventos if e["tipo"] in (
            "EJ_PROPUESTA", "EJ_ENVIO", "EJ_ACEPTACION", "EJ_FILL_TOTAL", "EJ_PROTECCION")]
        self.assertEqual(orden, ["EJ_PROPUESTA", "EJ_ENVIO", "EJ_ACEPTACION", "EJ_FILL_TOTAL", "EJ_PROTECCION"])

    def test_orden_rechazada_o_vencida_por_la_plataforma(self):
        for estado, esperado in (("rejected", "RECHAZADA"), ("expired", "SIN_EFECTO"), ("canceled", "SIN_EFECTO")):
            with self.subTest(estado=estado):
                self.setUp()
                self.montar()
                self.pf.llenado_inmediato = False
                self.conectar()
                self.entrar()
                orden = next(iter(self.pf.ordenes.values()))
                orden.update(status=estado, reject_reason="book_unavailable")
                self.pf._frame("order", estado, order=dict(orden))
                self.entregar()
                self.assertIsNone(self.viva())
                self.assertEqual(self.libro.ultima_intencion()["estado"], esperado)
                self.reloj.avanzar(120)
                self.assertEqual(self.entrar(mercado="NAS100")["estado"], "ACEPTADA")     # ya no bloquea
                self.doCleanups()

    def test_el_fill_total_de_la_entrada_se_informa_una_sola_vez(self):
        """La orden figura ejecutada antes de ver su fill (camino REST): un solo EJ_FILL_TOTAL, con su fill."""
        self.montar()
        self.pf.fallar("POST", "/v1/orders", "perder")                # la respuesta se pierde; la orden se ejecutó
        self.assertEqual(self.entrar()["estado"], "PROTEGIDA")
        self.conectar()
        self.ej.conciliar("prueba", critico=True)
        totales = [e for e in self.de_tipo("EJ_FILL_TOTAL") if e["papel"] == "ENTRADA"]
        self.assertEqual(len(totales), 1)
        self.assertTrue(totales[0]["fill_id"])
        self.assertEqual(len(self.libro.fills(self.viva()["id"], "ENTRADA")), 1)

    def test_orden_que_se_ejecuto_con_el_proceso_caido(self):
        self.montar()
        self.pf.llenado_inmediato = False
        self.entrar()
        self.assertEqual(self.viva()["estado"], "ACEPTADA")
        self.pf.avanzar()                                             # se ejecuta mientras no hay nadie mirando
        self.pf.drenar()                                              # esos eventos del flujo se perdieron
        self.reiniciar()
        i = self.viva()
        self.assertEqual(i["estado"], "PROTEGIDA")
        self.assertEqual(len(self.libro.fills(i["id"], "ENTRADA")), 1)   # recuperado del histórico paginado
        self.assertEqual(len(self.entradas_enviadas()), 1)


class FillsUnaSolaVez(Caso):
    def test_un_fill_repetido_por_flujo_replay_y_rest_se_cuenta_una_vez(self):
        self.montar()
        self.conectar()
        self.entrar()
        frames = self.pf.drenar()
        fills = [f for f in frames if f["type"] == "fill"]
        for frame in frames:
            self.flujo.procesar(frame)
        i = self.viva()
        cantidad = i["llenado"]
        for frame in fills:                                           # replay del mismo fill
            self.ej.al_fill(dict(frame["fill"]), replay=True)
        self.ej.conciliar("prueba", critico=True)                     # y otra vez por REST
        self.assertEqual(self.viva()["llenado"], cantidad)
        self.assertEqual(len(self.libro.fills(i["id"], "ENTRADA")), 1)
        self.assertEqual(self.tipos().count("EJ_FILL_TOTAL"), 1)

    def test_un_fill_propio_que_llega_despues_del_cierre_no_es_actividad_externa(self):
        self.montar()
        self.conectar()
        self.entrar()
        self.entregar()
        self.pf.disparar("take_profit")
        frames = self.pf.drenar()
        cerrada = next(f["position"] for f in frames if f["type"] == "position")
        self.ej.al_posicion("closed", cerrada)                       # primero llega el cierre de la posición
        self.assertIsNone(self.viva())
        self.assertEqual(self.de_tipo("EJ_CIERRE")[-1]["motivo"], "OBJETIVO")
        for frame in frames:                                          # y recién después su fill y sus órdenes
            if frame["type"] == "fill":
                self.ej.al_fill(frame["fill"])
            elif frame["type"] == "order":
                self.ej.al_orden(frame["event"], frame["order"])
        self.assertEqual(self.libro.bloqueos(), {})
        self.assertNotIn("EJ_AJENO", self.tipos())
        salidas = [f for f in self.libro.fills() if f["papel"] == "SALIDA"]
        self.assertEqual(len(salidas), 1)
        self.assertEqual(salidas[0]["intencion_id"], self.libro.ultima_intencion()["id"])
        self.reloj.avanzar(120)
        self.assertEqual(self.entrar(mercado="NAS100")["estado"], "ACEPTADA")

    def test_pnl_neto_por_saldo_sin_doble_conteo(self):
        self.montar()
        self.conectar()
        saldo_inicial = self.pf.cuenta["balance"]
        self.entrar()
        self.entregar()
        self.pf.disparar("take_profit")
        frames = self.pf.drenar()
        for frame in frames + frames:                                 # todos los eventos llegan dos veces
            try:
                self.flujo.procesar(frame)
            except Exception:
                pass
        cierres = self.de_tipo("EJ_CIERRE")
        self.assertEqual(len(cierres), 1)
        from decimal import Decimal as D
        self.assertEqual(D(cierres[0]["pnl_neto"]), self.pf.cuenta["balance"] - saldo_inicial)
        comisiones = sum(e["fee"] for e in self.pf.ejecuciones)
        bruto = sum(e["realized_pnl"] for e in self.pf.ejecuciones)
        self.assertEqual(D(cierres[0]["pnl_neto"]), bruto - comisiones)   # comisiones contadas una sola vez
        self.assertEqual(self.ej.control.estado()["racha"], 0)


if __name__ == "__main__":
    unittest.main()
