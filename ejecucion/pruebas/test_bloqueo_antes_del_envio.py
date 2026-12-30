"""Clave cruzada, cuenta equivocada, solo lectura, copia activa o nivel incierto:
la entrada queda bloqueada antes del envío. Se comprueba sobre las solicitudes
que efectivamente salieron del adaptador."""
from decimal import Decimal as D
import unittest

from ejecucion.arranque import elegir_cuenta
from ejecucion.cliente import Autorizacion, ClienteLive, ClienteLiveLectura, ClienteSandbox, PresupuestoGET
from ejecucion.ejecutor import Ejecutor
from ejecucion.errores import (DestinoNoPermitido, ErrorEjecucion, EscrituraBloqueada, PresupuestoAgotado)
from ejecucion.modos import ENTORNO_SANDBOX, LIVE, LIVE_READ_ONLY, SANDBOX
from ejecucion.registro import Libro
from ejecucion.riesgo import Veto, cotizacion_de, dimensionar, reglas_de
from ejecucion.secretos import Secreto

from .base import CUENTA, Caso, config_de
from .plataforma_falsa import CLAVE_LIVE, CLAVE_LIVE_LECTURA, CLAVE_TEST


class ClavesYCuentas(Caso):
    def test_clave_cruzada_no_envia_nada(self):
        pf = self.plataforma_de(SANDBOX)
        for clase, clave in ((ClienteSandbox, CLAVE_LIVE), (ClienteLive, CLAVE_TEST),
                             (ClienteLiveLectura, CLAVE_TEST), (ClienteSandbox, "mfp_partner_FICTICIA_0001")):
            with self.subTest(clase=clase.__name__):
                argumentos = (Secreto(clave), pf) if clase is ClienteLiveLectura else (
                    Secreto(clave), pf, Autorizacion(SANDBOX, CUENTA, abrir=True, reducir=True))
                self.assertRaises(DestinoNoPermitido, clase, *argumentos)
        self.assertEqual(pf.solicitudes, [])

    def test_el_host_informa_otro_entorno_y_la_clave_no_viaja(self):
        pf = self.plataforma_de(SANDBOX)
        pf.entorno = "live"                              # un host de sandbox que dice ser live
        cliente = self.cliente_de(SANDBOX, pf, Autorizacion(SANDBOX, CUENTA, abrir=True, reducir=True))
        self.assertRaises(DestinoNoPermitido, cliente.cuentas)
        self.assertEqual([s["ruta"] for s in pf.solicitudes], ["/v1"])
        self.assertFalse(any(s["autenticada"] for s in pf.solicitudes))

    def test_cuenta_equivocada(self):
        pf = self.plataforma_de(SANDBOX)
        cliente = self.cliente_de(SANDBOX, pf, Autorizacion(SANDBOX, CUENTA, abrir=True, reducir=True))
        self.assertRaises(DestinoNoPermitido, elegir_cuenta, cliente,
                          config_de(SANDBOX, cuenta_permitida="cta-de-otro"), SANDBOX)
        self.assertEqual(pf.escrituras(), [])
        # Un registro de otra cuenta no se puede usar con este cliente.
        cliente.fijar_cuenta(CUENTA)
        libro = Libro.abrir(self.estado, "sandbox", "cta-de-otro", self.reloj)
        self.addCleanup(libro.cerrar)
        self.assertRaises(ErrorEjecucion, Ejecutor, SANDBOX, cliente, libro, config_de(SANDBOX),
                          Autorizacion(SANDBOX, CUENTA, abrir=True, reducir=True))
        # Una entrada dirigida a otra cuenta no sale aunque alguien la arme a mano.
        cuerpo = ('{"account_id":"cta-de-otro","market_id":"binance|BTCUSDT","side":"buy","size":0.001,'
                  '"leverage":1,"margin_mode":"isolated","stop_loss_price":99000,"take_profit_price":101000}')
        self.assertRaises(DestinoNoPermitido, cliente.crear_orden, cuerpo, "clave-idem")
        self.assertEqual(pf.escrituras(), [])

    def test_en_live_la_clave_debe_ver_una_sola_cuenta(self):
        pf = self.plataforma_de(LIVE)
        pf.otras_cuentas.append({**pf.cuenta, "id": "cta-segunda"})
        cliente = self.cliente_de(LIVE, pf, Autorizacion(LIVE, CUENTA, nivel=1))
        self.assertRaises(DestinoNoPermitido, elegir_cuenta, cliente, config_de(LIVE), LIVE)
        self.assertEqual(pf.escrituras(), [])

    def test_el_registro_se_separa_por_entorno_y_cuenta(self):
        a = Libro.abrir(self.estado, "sandbox", CUENTA, self.reloj)
        b = Libro.abrir(self.estado, "live", CUENTA, self.reloj)
        c = Libro.abrir(self.estado, "live", "cta-otra", self.reloj)
        for libro in (a, b, c):
            self.addCleanup(libro.cerrar)
        self.assertEqual(len({a.ruta, b.ruta, c.ruta}), 3)
        self.assertNotIn(CUENTA, str(a.ruta))
        a.bloquear("PAUSA_OPERADOR", "", True)
        self.assertEqual((b.bloqueos(), c.bloqueos()), ({}, {}))


class SoloLectura(Caso):
    def test_cliente_de_lectura_no_tiene_escrituras(self):
        pf = self.plataforma_de(LIVE_READ_ONLY)
        cliente = self.cliente_de(LIVE_READ_ONLY, pf)
        cliente.fijar_cuenta(CUENTA)
        for nombre in ("crear_orden", "cancelar_orden", "cerrar_posicion", "salidas_posicion"):
            self.assertFalse(hasattr(cliente, nombre))
        for metodo in ("POST", "PUT", "DELETE"):
            self.assertRaises(EscrituraBloqueada, cliente._pedir, metodo, "/v1/orders", cuerpo={})
        self.assertEqual(pf.solicitudes, [])
        self.assertEqual(len(cliente.posiciones()), 0)
        self.assertTrue(all(s["metodo"] == "GET" for s in pf.solicitudes))

    def test_live_read_only_propone_y_no_envia(self):
        self.montar(LIVE_READ_ONLY)
        self.assertEqual(self.ej.estado()["estado"], "OBSERVANDO")
        resultado = self.entrar()
        self.assertEqual(resultado["estado"], "VETADA")
        self.assertIn("solo lectura", resultado["motivo"])
        self.assertEqual(self.pf.escrituras(), [])
        self.assertEqual(self.tipos().count("EJ_PROPUESTA"), 1)

    def test_sin_armado_el_cliente_live_tampoco_envia(self):
        pf = self.plataforma_de(LIVE)
        aut = Autorizacion(LIVE, CUENTA, nivel=1, abrir=False, reducir=True)
        cliente = self.cliente_de(LIVE, pf, aut)
        cliente.fijar_cuenta(CUENTA)
        cuerpo = ('{"account_id":"%s","market_id":"binance|BTCUSDT","side":"buy","size":0.001,"leverage":1,'
                  '"margin_mode":"isolated","stop_loss_price":99000,"take_profit_price":101000}' % CUENTA)
        self.assertRaises(EscrituraBloqueada, cliente.crear_orden, cuerpo, "k1")
        sin_stop = cuerpo.replace('"stop_loss_price":99000,', "")
        aut.armar(CUENTA, 1)
        self.assertRaises(EscrituraBloqueada, cliente.crear_orden, sin_stop, "k2")   # sin SL/TP no se abre
        self.assertEqual(pf.escrituras(), [])


class RestriccionesDeLaCuenta(Caso):
    def bloqueada(self, causa):
        self.assertIn(causa, self.libro.bloqueos())
        resultado = self.entrar()
        self.assertEqual(resultado["estado"], "VETADA")
        self.assertIn(causa, resultado["motivo"])
        self.assertEqual(self.entradas_enviadas(), [])
        self.assertEqual(self.pf.escrituras(), [])
        self.assertIsNone(self.viva())

    def test_grupo_de_copia_habilitado(self):
        pf = self.plataforma_de(SANDBOX)
        pf.copias.append({"config_id": "c1", "enabled": True, "source_account_id": CUENTA,
                          "targets": [{"account_id": "cta-seguidora", "multiplier_bps": 10000}],
                          "policy_version": 1, "updated_at": 0})
        self.montar(plataforma=pf)
        self.bloqueada("COPIA_ACTIVA")

    def test_cuenta_seguidora_o_copia_detenida_sin_limpiar(self):
        for copia in ({"enabled": True, "source_account_id": "lider", "targets": [{"account_id": CUENTA}]},
                      {"enabled": False, "stop_cleanup_pending": True, "source_account_id": CUENTA, "targets": []}):
            with self.subTest(copia=copia):
                self.setUp()
                pf = self.plataforma_de(SANDBOX)
                pf.copias.append({"config_id": "c1", **copia})
                self.montar(plataforma=pf)
                self.bloqueada("COPIA_ACTIVA")
                self.doCleanups()

    def test_politica_de_la_plataforma(self):
        casos = {"copy_follower_locked": "COPIA_ACTIVA", "manual_trading_blocked": "NEGOCIACION_BLOQUEADA",
                 "opening_exposure_restricted": "APERTURA_RESTRINGIDA", "payout_pending": "PAGO_PENDIENTE"}
        for campo, causa in casos.items():
            with self.subTest(campo=campo):
                self.setUp()
                pf = self.plataforma_de(SANDBOX)
                pf.politica[campo] = True
                self.montar(plataforma=pf)
                self.bloqueada(causa)
                self.doCleanups()

    def test_solo_reduccion_y_plataforma_detenida(self):
        for cambio, causa in (({"restriction": {"restriction": "reduce_only", "reason": "x", "flagged_at": 0}},
                               "SOLO_REDUCCION"),
                              ({"trading_halt": {"platform": True, "categories": []}}, "PLATAFORMA_DETENIDA")):
            with self.subTest(causa=causa):
                self.setUp()
                pf = self.plataforma_de(SANDBOX)
                pf.politica.update(cambio)
                self.montar(plataforma=pf)
                self.bloqueada(causa)
                self.doCleanups()

    def test_categoria_detenida_veta_solo_ese_mercado(self):
        pf = self.plataforma_de(SANDBOX)
        pf.politica["trading_halt"] = {"platform": False, "categories": ["indices"]}
        self.montar(plataforma=pf)
        resultado = self.entrar(mercado="NAS100")
        self.assertEqual(resultado["estado"], "VETADA")
        self.assertIn("indices", resultado["motivo"])
        self.assertEqual(self.entradas_enviadas(), [])

    def test_no_se_pudo_comprobar_la_copia(self):
        pf = self.plataforma_de(SANDBOX)
        pf.fallar("GET", "/v1/copy-trading", "http", estado=503)
        self.montar(plataforma=pf)
        self.bloqueada("INFORMACION_CRITICA")

    def test_cuenta_inactiva(self):
        pf = self.plataforma_de(SANDBOX)
        pf.cuenta["status"] = "failed"
        self.montar(plataforma=pf)
        self.bloqueada("CUENTA_INACTIVA")

    def test_actividad_externa_sin_conciliar(self):
        pf = self.plataforma_de(SANDBOX)
        pf.posicion_externa()
        self.montar(plataforma=pf)
        self.bloqueada("ACTIVIDAD_EXTERNA")
        self.assertIsNone(self.viva())                     # no se apropia de la posición desconocida
        self.assertIn("ACTIVIDAD_EXTERNA", self.ej.estado()["causas"])

    def test_sin_conexion_al_iniciar(self):
        pf = self.plataforma_de(SANDBOX)
        pf.fallar("GET", "/v1/accounts/", "caer")
        self.montar(plataforma=pf)
        self.bloqueada("SIN_SINCRONIZAR")


class NivelIncierto(Caso):
    def vetada_por(self, causa):
        self.assertIn(causa, self.libro.bloqueos())
        self.assertEqual(self.entrar()["estado"], "VETADA")
        self.assertEqual(self.pf.escrituras(), [])

    def test_meta_que_no_corresponde_a_un_nivel(self):
        self.montar(LIVE, meta="5300")
        self.assertIsNone(self.ej.nivel)
        self.vetada_por("NIVEL_INCIERTO")

    def test_nivel_declarado_distinto_del_inferido(self):
        self.montar(LIVE, meta="5400")                     # la cuenta está en el nivel 2 y se declaró 1
        self.assertEqual(self.ej.nivel, 2)
        self.vetada_por("NIVEL_INCIERTO")

    def test_cuenta_que_no_cumple_las_reglas_publicadas(self):
        self.montar(LIVE, piso="4500")
        self.vetada_por("REGLAS_DISTINTAS")

    def test_falta_el_vencimiento_o_ya_paso(self):
        self.montar(LIVE, config=config_de(LIVE, vence_declarado_utc=None))
        self.vetada_por("VENCIMIENTO")
        self.doCleanups()
        self.setUp()
        self.montar(LIVE, config=config_de(LIVE, vence_declarado_utc="2027-01-15T08:01:00Z"))
        self.vetada_por("VENCIMIENTO")

    def test_niveles_validos_se_reconocen(self):
        for nivel, meta in enumerate(("5250", "5400", "5500", "5750", "5950"), 1):
            with self.subTest(nivel=nivel):
                self.setUp()
                self.montar(LIVE, meta=meta, config=config_de(LIVE, nivel_declarado=nivel))
                self.assertEqual((self.ej.nivel, self.libro.bloqueos()), (nivel, {}))
                self.doCleanups()


class TamanoYRiesgo(Caso):
    """Prueba Sandbox con equity inicial de USD 100.000: riesgo interno de Ascent preservado
    y resultados separados."""

    def test_el_tamano_no_escala_con_el_saldo_de_sandbox(self):
        self.montar()
        self.entrar()
        cuerpo = self.entradas_enviadas()[0]["cuerpo"]
        i = self.viva()
        self.assertLessEqual(D(i["riesgo"]), 10)
        self.assertLessEqual(D(str(cuerpo["size"])) * 100020, 2500)      # nocional máximo de v0.3
        self.assertEqual(D(str(cuerpo["size"])), D(i["cantidad"]))
        estado = self.ej.estado()
        self.assertEqual(estado["cuenta_prueba"]["saldo_inicial"], 100000)
        self.assertLess(abs(estado["equity"] - 5000), 5)                  # referencia Ascent, no el saldo
        self.assertEqual(estado["meta"], 5250)
        self.assertLess(estado["margen_piso"], 255)

    def test_la_misma_propuesta_da_el_mismo_tamano_en_live_de_5000(self):
        self.montar()
        self.entrar()
        en_sandbox = self.entradas_enviadas()[0]["cuerpo"]["size"]
        self.doCleanups()
        self.setUp()
        self.montar(LIVE)
        self.entrar()
        self.assertEqual(self.entradas_enviadas()[0]["cuerpo"]["size"], en_sandbox)

    def test_resultados_separados_de_la_cuenta_de_prueba(self):
        self.montar()
        self.conectar()
        self.entrar()
        self.entregar()
        self.pf.disparar("stop_loss")
        self.entregar()
        cierre = self.de_tipo("EJ_CIERRE")[-1]
        self.assertEqual(cierre["estado"], "CONFIRMADO")
        pnl = D(cierre["pnl_neto"])
        self.assertTrue(-11 < pnl < -5)                                    # pérdida acotada al riesgo de Ascent
        estado = self.ej.estado()
        self.assertEqual(estado["equity"], 5000 + pnl)                     # referencia Ascent
        self.assertEqual(estado["cuenta_prueba"]["saldo"], 100000 + pnl)   # cuenta de prueba, aparte
        self.assertEqual(D(cierre["saldo"]), 100000 + pnl)

    def test_entrada_con_sl_tp_adjuntos_y_tolerancia_explicita(self):
        self.montar()
        self.entrar(accion="SHORT", mercado="NAS100", stop=40, objetivo=90)
        cuerpo = self.entradas_enviadas()[0]["cuerpo"]
        self.assertEqual((cuerpo["type"], cuerpo["side"], cuerpo["market_id"], cuerpo["account_id"]),
                         ("market", "sell", "composite|XYZ100", CUENTA))
        self.assertEqual((cuerpo["stop_loss_price"], cuerpo["take_profit_price"]), (20080, 19820))
        self.assertEqual((cuerpo["slippage_tolerance_bps"], cuerpo["leverage"], cuerpo["margin_mode"]),
                         (10, 1, "isolated"))
        self.assertNotIn("reduce_only", cuerpo)
        self.assertTrue(cuerpo["client_order_id"].startswith("al-"))
        envio = self.entradas_enviadas()[0]
        self.assertTrue(envio["idem"])
        self.assertEqual(envio["host"], ENTORNO_SANDBOX.host)

    def dimension(self, **cambios):
        pf = self.plataforma_de(SANDBOX)
        base = dict(simbolo="BTCUSDT", accion="LONG", stop_pb=50, objetivo_pb=100,
                    cot=cotizacion_de(pf._cotizar("binance|BTCUSDT", {"side": "buy", "size": "0.001"}) and {
                        "status": "ok", "bid": D("99990"), "ask": D("100010"), "mid": D("100000"),
                        "time": int(self.reloj() * 1000), "fillable": True}),
                    reglas=reglas_de("BTCUSDT", pf.mercados), limites=config_de().limites,
                    cfg=config_de().ejecucion, eq_ref=D("5000"), base_dia=D("5000"), politica=pf.politica)
        base.update(cambios)
        return dimensionar(**base)

    def test_redondeo_hacia_menor_exposicion(self):
        plan = self.dimension(stop_pb=37, objetivo_pb=83)
        self.assertEqual(plan.cantidad % D("0.00001"), 0)
        self.assertEqual(plan.stop % D("0.1"), 0)
        self.assertGreaterEqual(plan.stop, D("100000") * (1 - D("0.0037")))      # stop más cerca, no más lejos
        self.assertLessEqual(plan.objetivo, D("100000") * (1 + D("0.0083")))
        self.assertLessEqual(plan.riesgo, 10)
        self.assertGreater(plan.riesgo, D("9.9"))
        corto = self.dimension(accion="SHORT", stop_pb=37, objetivo_pb=83)
        self.assertLessEqual(corto.stop, D("100000") * (1 + D("0.0037")))
        self.assertGreaterEqual(corto.objetivo, D("100000") * (1 - D("0.0083")))

    def test_limites_mas_restrictivos(self):
        ajustado = self.dimension(stop_pb=3)
        self.assertLessEqual(ajustado.nocional, 2500)                              # manda el tope de nocional
        self.assertLess(ajustado.riesgo, 9)
        self.assertRaises(Veto, self.dimension, stop_pb=1)                         # stop dentro del spread
        self.assertLessEqual(self.dimension(eq_ref=D("4780"), base_dia=D("4780")).riesgo, 5)          # reserva sobre el piso
        self.assertLessEqual(self.dimension(eq_ref=D("4975"), base_dia=D("5000")).riesgo, 5)   # corte diario
        for eq, base in ((D("4775.5"), D("5000")), (D("4970.5"), D("5000"))):
            with self.assertRaises(Veto) as ctx:
                self.dimension(eq_ref=eq, base_dia=base)
            self.assertIn("margen de riesgo", ctx.exception.motivo)

    def test_veto_si_el_minimo_supera_el_presupuesto(self):
        pf = self.plataforma_de(SANDBOX)
        mercados = [dict(m, min_size=D("0.5")) for m in pf.mercados]
        with self.assertRaises(Veto) as ctx:
            self.dimension(reglas=reglas_de("BTCUSDT", mercados))
        self.assertIn("mínimo", ctx.exception.motivo)

    def test_veto_por_objetivo_insuficiente_y_lado_incorrecto(self):
        self.assertRaises(Veto, self.dimension, stop_pb=50, objetivo_pb=1)
        cruzada = {"status": "ok", "bid": D("100"), "ask": D("99"), "mid": D("99.5"), "time": 1}
        self.assertRaises(Veto, cotizacion_de, cruzada)
        self.assertRaises(Veto, cotizacion_de, {"status": "ok", "bid": 1, "ask": 2, "mid": None, "time": 1})

    def test_catalogo_ambiguo_o_mercado_deshabilitado(self):
        pf = self.plataforma_de(SANDBOX)
        self.assertRaises(Veto, reglas_de, "BTCUSDT", pf.mercados + [dict(pf.mercados[0])])
        self.assertRaises(Veto, reglas_de, "BTCUSDT", [])
        self.assertRaises(Veto, reglas_de, "BTCUSDT", [dict(pf.mercados[0], trading_enabled=False)])
        self.assertRaises(Veto, reglas_de, "BTCUSDT", [dict(pf.mercados[0], reduce_only=True)])
        self.assertRaises(Veto, reglas_de, "BTCUSDT", [dict(pf.mercados[0], contract_size=10)])

    def test_cotizacion_vieja_veta(self):
        self.montar()
        original = self.pf._ms
        self.pf._ms = lambda: original() - 60_000          # la plataforma entrega una cotización de hace un minuto
        resultado = self.entrar()
        self.assertEqual(resultado["estado"], "VETADA")
        self.assertIn("cotización vieja", resultado["motivo"])
        self.assertEqual(self.entradas_enviadas(), [])

    def test_propuesta_vencida_o_anticipada_no_se_envia(self):
        self.montar()
        p = self.proponer()
        self.assertEqual(self.ej.ejecutar(p["id"])["estado"], "VETADA")        # todavía no llegó la apertura
        self.setUp()
        self.montar()
        p = self.proponer()
        self.reloj.t = self.t0 + 60 + 11                                       # pasó la vigencia de 10 s
        resultado = self.ej.ejecutar(p["id"])
        self.assertEqual(resultado["estado"], "VENCIDA")
        self.assertEqual(self.entradas_enviadas(), [])

    def test_mercado_fuera_del_conjunto_que_vio_codex(self):
        self.montar()
        resultado = self.entrar(mercado="BTCUSDT", candidatos=["NAS100", "ETHUSDT"])
        self.assertEqual(resultado["estado"], "VETADA")
        self.assertIn("conjunto que vio Codex", resultado["motivo"])
        self.assertEqual(self.entradas_enviadas(), [])

    def test_la_posicion_se_sigue_gestionando_aunque_salga_del_ranking(self):
        """Con escáner: el conjunto que vio Codex cambia, la posición abierta se sigue vigilando."""
        self.montar()
        self.conectar()
        self.assertEqual(self.entrar(mercado="BTCUSDT", candidatos=["BTCUSDT", "NAS100"])["estado"], "ACEPTADA")
        self.entregar()
        self.reloj.avanzar(900)                             # nuevo ranking: BTCUSDT ya no está entre los candidatos
        resultado = self.entrar(mercado="NAS100", candidatos=["NAS100", "ETHUSDT"])
        self.assertEqual(resultado["estado"], "VETADA")     # una posición global: no hay segunda entrada
        self.assertEqual(len(self.entradas_enviadas()), 1)
        self.ej.tick()
        self.assertEqual(self.viva()["mercado"], "BTCUSDT")
        self.assertTrue(self.ej.estado()["cobertura"]["completa"])
        self.pf.disparar("stop_loss")                       # y su salida se procesa igual
        self.entregar()
        self.assertEqual(self.de_tipo("EJ_CIERRE")[-1]["estado"], "CONFIRMADO")

    def test_presupuesto_de_lecturas(self):
        presupuesto = PresupuestoGET(ENTORNO_SANDBOX, self.reloj)
        for _ in range(25):
            presupuesto.consumir()
        self.assertRaises(PresupuestoAgotado, presupuesto.consumir)       # deja reserva por minuto
        for _ in range(5):
            presupuesto.consumir(critico=True)
        self.assertRaises(PresupuestoAgotado, presupuesto.consumir, True)
        self.reloj.avanzar(61)
        for _ in range(20):
            presupuesto.consumir()
        self.assertRaises(PresupuestoAgotado, presupuesto.consumir)       # deja reserva por hora: 50 de 60
        self.assertTrue(presupuesto.disponible(critico=True))
        self.reloj.avanzar(3600)
        self.assertTrue(presupuesto.disponible())


if __name__ == "__main__":
    unittest.main()


class TransporteReal(unittest.TestCase):
    """El transporte HTTPS no habla en texto claro ni acepta un servidor sin TLS válido.
    Usa solo un puerto local de esta PC; no sale a internet."""

    def test_sin_tls_valido_la_solicitud_no_sale(self):
        import socket
        import threading
        from ejecucion.errores import ErrorSinEnvio
        from ejecucion.transporte import TransporteHTTPS
        recibido = []
        servidor = socket.socket()
        servidor.bind(("127.0.0.1", 0))
        servidor.listen(1)
        servidor.settimeout(5)

        def atender():
            try:
                conexion, _ = servidor.accept()
                conexion.settimeout(2)
                try:
                    recibido.append(conexion.recv(4096))     # llega el saludo TLS, nunca una solicitud HTTP
                    conexion.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}")
                except OSError:
                    pass
                conexion.close()
            except OSError:
                pass

        hilo = threading.Thread(target=atender, daemon=True)
        hilo.start()
        transporte = TransporteHTTPS(puerto=servidor.getsockname()[1])
        cabeceras = {"Authorization": "Bearer fp_test_FICTICIA_SOLO_PRUEBAS_0001"}
        with self.assertRaises(ErrorSinEnvio) as ctx:
            transporte.enviar("GET", "127.0.0.1", "/v1/accounts", cabeceras, None, 3)
        hilo.join(5)
        servidor.close()
        self.assertNotIn("FICTICIA", str(ctx.exception))
        for datos in recibido:
            self.assertNotIn(b"FICTICIA", datos)             # la clave no viajó
            self.assertNotIn(b"GET /v1", datos)
