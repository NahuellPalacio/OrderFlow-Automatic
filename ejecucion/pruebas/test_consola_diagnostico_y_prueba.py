"""Consola de operador, diagnóstico previo sin escritura y prueba de integración de Sandbox.
La prueba de Sandbox se ejercita solo contra el doble: no usa red ni produce evidencia."""
from decimal import Decimal as D
import json
from pathlib import Path
import threading
import unittest

from ejecucion import config as configuracion
from ejecucion import consola, prueba_sandbox
from ejecucion.armado import SANDBOX_COMPLETA, Evidencias
from ejecucion.arranque import candado_de
from ejecucion.diagnostico import diagnosticar, texto
from ejecucion.modos import LIVE, LIVE_READ_ONLY, LOCAL, SANDBOX
from ejecucion.registro import Libro
from ejecucion.secretos import Secreto

from .base import CUENTA, Caso, config_de
from .plataforma_falsa import CLAVE_LIVE_LECTURA, CLAVE_TEST, ConexionFalsa


class Diagnostico(Caso):
    def informe(self, modo, pf, config=None):
        return diagnosticar(self.cliente_de(modo, pf), config or config_de(modo), modo, self.reloj)

    def test_sandbox_muestra_cuenta_de_prueba_y_referencia_ascent_por_separado(self):
        pf = self.plataforma_de(SANDBOX)
        d = self.informe(SANDBOX, pf)
        self.assertEqual((d["saldo"], d["saldo_inicial"]), (100000, 100000))
        self.assertEqual((d["referencia_ascent"]["inicio"], d["referencia_ascent"]["piso"],
                          d["referencia_ascent"]["meta"]), (5000, 4750, 5250))
        self.assertEqual(d["bloqueos"], [])
        self.assertTrue(len(d["discrepancias"]) >= 3)                # saldo inicial, piso y meta distintos
        salida = texto(d)
        for esperado in ("Cuenta de prueba", "Referencia Ascent", "Discrepancias con el plan Ascent",
                         "Limitaciones de la comprobación", "sin escritura"):
            self.assertIn(esperado, salida)
        self.assertTrue(all(s["metodo"] == "GET" for s in pf.solicitudes))
        self.assertFalse(pf.solicitudes[0]["autenticada"])           # primero el entorno, sin clave

    def test_live_de_solo_lectura_completo(self):
        pf = self.plataforma_de(LIVE_READ_ONLY)
        d = self.informe(LIVE_READ_ONLY, pf)
        self.assertEqual((d["nivel_inferido"], d["nivel_declarado"], d["equity"], d["piso"], d["margen_piso"],
                          d["meta"]), (1, 1, 5000, 4750, 250, 5250))
        self.assertEqual(d["bloqueos"], [])
        self.assertEqual(d["cuentas_visibles"], 1)
        self.assertIn("no informa si la clave es Read Only", " ".join(d["limitaciones"]))
        self.assertIn("declarado; la API no lo informa", texto(d))
        self.assertEqual(pf.escrituras(), [])

    def test_ambiguedades_bloquean(self):
        casos = {
            "dos cuentas": lambda pf: pf.otras_cuentas.append({**pf.cuenta, "id": "cta-2"}),
            "nivel sin correspondencia": lambda pf: setattr(pf, "meta", D("5300")),
            "posición ajena": lambda pf: pf.posicion_externa(),
            "copia activa": lambda pf: pf.copias.append({"config_id": "c", "enabled": True,
                                                         "source_account_id": CUENTA, "targets": []}),
            "negociación bloqueada": lambda pf: pf.politica.update(manual_trading_blocked=True),
            "cuenta fallada": lambda pf: pf.cuenta.update(status="failed"),
            "sin política": lambda pf: pf.fallar("GET", f"/v1/accounts/{CUENTA}/trading-policy", "http", estado=503),
        }
        for nombre, preparar in casos.items():
            with self.subTest(nombre):
                pf = self.plataforma_de(LIVE_READ_ONLY)
                preparar(pf)
                d = self.informe(LIVE_READ_ONLY, pf)
                self.assertTrue(d["bloqueos"], nombre)
                self.assertIn("ENTRADAS BLOQUEADAS", texto(d))
                self.assertEqual(pf.escrituras(), [])

    def test_nivel_declarado_distinto_y_vencimiento(self):
        pf = self.plataforma_de(LIVE_READ_ONLY, meta="5400")
        self.assertIn("nivel inferido es 2", " ".join(self.informe(LIVE_READ_ONLY, pf)["bloqueos"]))
        pf = self.plataforma_de(LIVE_READ_ONLY)
        d = self.informe(LIVE_READ_ONLY, pf, config_de(LIVE_READ_ONLY, vence_declarado_utc=None))
        self.assertIn("vencimiento", " ".join(d["bloqueos"]))

    def test_cuenta_configurada_fuera_del_alcance(self):
        pf = self.plataforma_de(SANDBOX)
        d = self.informe(SANDBOX, pf, config_de(SANDBOX, cuenta_permitida="cta-inexistente"))
        self.assertIn("no está al alcance", d["bloqueos"][0])
        self.assertIsNone(d["cuenta"])

    def test_protecciones_y_noticias(self):
        self.montar()
        self.conectar()
        self.entrar()
        self.entregar()
        i = self.viva()
        self.pf.fallas.clear()
        ahora = int(self.reloj() * 1000)
        original = self.pf._atender

        def con_noticia(metodo, camino, consulta, cuerpo, registro):
            if camino == "/v1/economic-calendar":
                return self.pf._ok({"generated_at": ahora, "truncated": False, "sources": [], "events": [{
                    "id": "e1", "title": "Dato de inflación", "scope": "macro_us", "payout_restricted": True,
                    "window_start": ahora - 60000, "window_end": ahora + 60000, "precision": "exact"}]})
            return original(metodo, camino, consulta, cuerpo, registro)

        self.pf._atender = con_noticia
        propias = dict(position_id=i["position_id"], order_ids={i["order_id"]}, client_order_ids=set())
        d = diagnosticar(self.cliente, self.config, SANDBOX, self.reloj, propias)
        self.assertEqual(d["bloqueos"], [])
        self.assertTrue(d["protecciones"][0]["completa"])
        self.assertTrue(d["posiciones"][0]["gestionada"])
        self.assertTrue(all(o["propia"] for o in d["ordenes"]))
        self.assertIn("Dato de inflación", d["noticias"][0])
        self.assertIn("cobertura completa", texto(d))


class ConsolaDeOperador(Caso):
    def setUp(self):
        super().setUp()
        self.salida = []

    def texto(self):
        return "\n".join(self.salida)

    def test_local_no_tiene_nada_externo_que_pausar_ni_cerrar(self):
        local = configuracion.Config()
        self.assertEqual(consola.pausar(local, self.estado, self.salida.append), 0)
        self.assertEqual(consola.cerrar_y_bloquear(local, self.estado, mostrar=self.salida.append), 1)
        self.assertEqual(consola.estado_local(local, self.estado, self.salida.append), 0)
        self.assertIn("LOCAL", self.texto())
        self.assertEqual(list(Path(self.estado).rglob("*.sqlite3")), [])
        self.assertIsNone(consola.diagnostico(local, estado=self.estado, mostrar=self.salida.append))

    def test_pausar_persiste_aunque_no_haya_ejecutor(self):
        config = config_de(SANDBOX)
        consola.pausar(config, self.estado, self.salida.append)
        self.assertIn("No hay un ejecutor en marcha", self.texto())
        self.montar(config=config)                                   # la próxima sesión arranca pausada
        self.assertTrue(self.libro.bloqueos()["PAUSA_OPERADOR"]["persistente"])
        self.assertEqual(self.entrar()["estado"], "VETADA")
        self.assertEqual(self.pf.escrituras(), [])

    def test_pausar_con_ejecutor_en_marcha_cancela_la_entrada_pendiente(self):
        self.montar()
        self.pf.llenado_inmediato = False
        self.entrar()
        candado = candado_de(self.estado, "sandbox", CUENTA).tomar()   # el proceso del ejecutor
        self.addCleanup(candado.soltar)
        consola.pausar(self.config, self.estado, self.salida.append)
        self.assertIn("El ejecutor en marcha cancela", self.texto())
        self.assertIn("PAUSA_OPERADOR", self.libro.bloqueos())         # vale desde ya, antes del próximo ciclo
        self.ej.tick()
        self.assertIsNone(self.viva())
        self.assertEqual(len(self.pf.enviadas("DELETE", "/v1/orders/")), 1)

    def test_cerrar_y_bloquear_pide_confirmacion_exacta(self):
        self.montar()
        self.conectar()
        self.entrar()
        self.entregar()
        self.libro.cerrar()
        antes = len(self.pf.escrituras())
        for respuesta in ("", "si", "CERRAR", "CERRAR LIVE ····0001", "cerrar sandbox ····0001"):
            codigo = consola.cerrar_y_bloquear(self.config, self.estado, leer=lambda _: respuesta,
                                               mostrar=self.salida.append, transporte=self.pf, reloj=self.reloj)
            self.assertEqual(codigo, 1)
        self.assertEqual(len(self.pf.escrituras()), antes)
        self.assertIn("No se envió nada", self.texto())

    def test_cerrar_y_bloquear_directo_sin_ejecutor_en_marcha(self):
        self.montar()
        self.conectar()
        self.entrar()
        self.entregar()
        self.libro.cerrar()                                            # la sesión terminó; quedó la posición
        self.assertEqual(len([p for p in self.pf.posiciones.values() if p["status"] == "open"]), 1)
        codigo = consola.cerrar_y_bloquear(
            self.config, self.estado, leer=lambda _: "CERRAR SANDBOX ····0001",
            pedir=lambda *_: Secreto(CLAVE_TEST), mostrar=self.salida.append, transporte=self.pf,
            esperar=self.esperar, reloj=self.reloj)
        self.assertEqual(codigo, 0)
        self.assertIn("CIERRE_CONFIRMADO", self.texto())
        self.assertEqual([p["status"] for p in self.pf.posiciones.values()], ["closed"])
        self.assertNotIn("FICTICIA", self.texto())
        libro = Libro.abrir(self.estado, "sandbox", CUENTA, self.reloj)
        self.addCleanup(libro.cerrar)
        self.assertIn("CIERRE_Y_BLOQUEO", libro.bloqueos())
        self.assertIsNone(libro.intencion_viva())

    def test_cerrar_y_bloquear_a_traves_del_ejecutor_en_marcha(self):
        self.montar()
        self.conectar()
        self.entrar()
        self.entregar()
        candado = candado_de(self.estado, "sandbox", CUENTA).tomar()
        self.addCleanup(candado.soltar)
        resultado = []

        def operador():
            resultado.append(consola.cerrar_y_bloquear(
                self.config, self.estado, leer=lambda _: "CERRAR SANDBOX ····0001",
                mostrar=self.salida.append, esperar=lambda s: __import__("time").sleep(0.01),
                espera_maxima=5))

        hilo = threading.Thread(target=operador)
        hilo.start()
        import time
        limite = time.time() + 5
        while time.time() < limite and not self.libro.mandos_pendientes():
            time.sleep(0.01)
        self.ej.tick()                                                 # el ejecutor atiende el mando
        hilo.join(5)
        self.assertEqual(resultado, [0])
        self.assertIn("Resultado: CIERRE_CONFIRMADO", self.texto())
        self.assertIsNone(self.viva())

    def test_en_solo_lectura_no_se_puede_cerrar_desde_aca(self):
        codigo = consola.cerrar_y_bloquear(config_de(LIVE_READ_ONLY), self.estado, mostrar=self.salida.append)
        self.assertEqual(codigo, 1)
        self.assertIn("Cerrá la posición en la plataforma", self.texto())

    def test_estado_local_sin_red(self):
        self.montar()
        self.conectar()
        self.pf.sin_salidas = True
        self.entrar()
        self.entregar()
        self.reloj.avanzar(9)
        self.aut._reducir = False
        self.ej.tick()
        pedidos = len(self.pf.solicitudes)
        self.libro.cerrar()
        consola.estado_local(self.config, self.estado, self.salida.append)
        salida = self.texto()
        self.assertEqual(len(self.pf.solicitudes), pedidos)            # no usó la red
        for esperado in ("Intención viva: LLENA", "INCIDENTE ABIERTO: EXPOSICION_SIN_PROTECCION",
                         "INCIDENTE_PROTECCION (persistente)", "····0001"):
            self.assertIn(esperado, salida)
        self.assertNotIn(CUENTA, salida)

    def test_reanudar_por_nombre_y_nunca_arma(self):
        self.montar(LIVE, armado=False)
        self.ej.pausar_entradas()
        self.libro.cerrar()
        consola.reanudar(self.config, self.estado, leer=lambda _: "pausa_operador, inventado",
                         mostrar=self.salida.append)
        self.assertIn("PAUSA_OPERADOR: levantado", self.texto())
        self.reiniciar()
        self.assertEqual(self.libro.bloqueos(), {})
        self.assertFalse(self.aut.abrir)                               # reanudar no arma Live
        self.assertEqual(self.entrar()["estado"], "VETADA")

    def test_observar_el_desafio_en_solo_lectura(self):
        import time
        pf = self.plataforma_de(LIVE_READ_ONLY)
        escritos = []

        class ConLatidos(ConexionFalsa):
            def recv(self, timeout=1):
                if not self.plataforma.frames:
                    time.sleep(0.001)
                    self.plataforma.latido()               # como la plataforma real: un latido periódico
                return super().recv(timeout)

        def abrir(url, clave):
            pf.saludo()
            return ConLatidos(pf, self.reloj)

        codigo = consola.observar(
            config_de(LIVE_READ_ONLY), minutos=1, estado=self.estado, pedir=lambda *_: Secreto(CLAVE_LIVE_LECTURA),
            mostrar=self.salida.append, transporte=pf, abrir_flujo=abrir, reloj=self.reloj,
            dormir=lambda s: (self.reloj.avanzar(s), time.sleep(0.002)), registro=escritos.append)
        self.assertEqual(codigo, 0)
        self.assertEqual(pf.escrituras(), [])                          # ninguna escritura hacia el desafío
        self.assertTrue(all(s["host"] == "developers.myfundedperpetuals.com" for s in pf.solicitudes))
        estados = [e for e in escritos if e["tipo"] == "EJ_ESTADO"]
        self.assertEqual({e["estado"] for e in estados}, {"OBSERVANDO"})
        self.assertEqual((estados[0]["modo"], estados[0]["nivel"], estados[0]["margen_piso"]),
                         ("LIVE_READ_ONLY", 1, "250"))
        self.assertIn("sin valor de evidencia", self.texto())          # con un doble no se habilita nada
        self.assertNotIn("FICTICIA", self.texto() + json.dumps(escritos))
        candado = candado_de(self.estado, "live", CUENTA).tomar()      # el candado quedó libre
        candado.soltar()
        self.assertEqual(consola.observar(config_de(SANDBOX), estado=self.estado, mostrar=self.salida.append), 1)

    def test_listar_cuentas_para_completar_la_configuracion(self):
        pf = self.plataforma_de(SANDBOX)
        pf.otras_cuentas.append({**pf.cuenta, "id": "cta-prueba-0002", "display_name": "Segunda"})
        codigo = consola.cuentas(self.estado, lambda _: "s", lambda *_: Secreto(CLAVE_TEST), self.salida.append,
                                 pf, self.reloj)
        self.assertEqual(codigo, 0)
        self.assertIn(f"id {CUENTA}", self.texto())                    # el id completo, para copiarlo
        self.assertIn("cta-prueba-0002", self.texto())
        self.assertNotIn("FICTICIA", self.texto())
        self.assertEqual([(s["metodo"], s["ruta"]) for s in pf.solicitudes],
                         [("GET", "/v1"), ("GET", "/v1/accounts")])
        self.assertEqual(consola.cuentas(self.estado, lambda _: "x", mostrar=self.salida.append, transporte=pf), 1)
        self.assertEqual(len(pf.solicitudes), 2)
        vivo = self.plataforma_de(LIVE_READ_ONLY)
        vivo.otras_cuentas.append({**vivo.cuenta, "id": "cta-otra"})
        consola.cuentas(self.estado, lambda _: "L", lambda *_: Secreto(CLAVE_LIVE_LECTURA), self.salida.append,
                        vivo, self.reloj)
        self.assertIn("UNA sola cuenta", self.texto())
        self.assertEqual(vivo.escrituras(), [])

    def test_volver_a_local_y_requisitos(self):
        carpeta = Path(self.estado) / "proyecto"
        carpeta.mkdir()
        (carpeta / configuracion.NOMBRE).write_text(json.dumps(
            {"modo": "LIVE", "cuenta_permitida": CUENTA, "nivel_declarado": 1,
             "live": {"habilitado": True, "habilitado_para_cuenta": CUENTA}}), encoding="utf-8")
        consola.volver_a_local(carpeta, self.salida.append)
        self.assertEqual(configuracion.cargar(carpeta).modo, LOCAL)
        faltan = consola.requisitos(config_de(LIVE), self.estado, self.salida.append)
        self.assertEqual(len(faltan), 2)
        self.assertIn("DESACTIVADA", self.texto())


class PruebaDeSandbox(Caso):
    """La prueba de integración queda deshabilitada. Acá solo se verifica su lógica con el doble."""

    def setUp(self):
        super().setUp()
        self.salida = []
        self.confirmaciones = []

    def correr(self, config=None, pf=None, respuesta="EJECUTAR PRUEBA SANDBOX ····0001", **kw):
        self.pf = pf or self.plataforma_de(SANDBOX)
        config = config or config_de(SANDBOX, sandbox={"prueba_habilitada": True})

        def leer(texto_):
            self.confirmaciones.append(texto_)
            return respuesta

        def abrir(url, clave):
            if self.pf.stream_id == "flujo-1" and not getattr(self, "_saludo", False):
                self._saludo = True
                self.pf.saludo()
            else:
                self.pf.saludo(reanudado=True)
            return ConexionFalsa(self.pf, self.reloj, paso=0.2)

        return prueba_sandbox.ejecutar(
            config, self.estado, leer, lambda *_: Secreto(CLAVE_TEST), self.salida.append, self.pf, abrir,
            self.reloj, lambda s: (self.reloj.avanzar(s), __import__("time").sleep(0.002)), None, plazo=30, **kw)

    def texto(self):
        return "\n".join(self.salida)

    def test_deshabilitada_por_defecto(self):
        pf = self.plataforma_de(SANDBOX)
        for config in (configuracion.Config(), config_de(SANDBOX), config_de(LIVE)):
            self.assertEqual(self.correr(config, pf), 1)
        self.assertEqual(pf.solicitudes, [])
        self.assertIn("DESHABILITADA", self.texto())
        self.assertEqual(self.confirmaciones, [])

    def test_sin_confirmacion_no_envia_ninguna_orden(self):
        self.assertEqual(self.correr(respuesta="no"), 1)
        self.assertEqual(self.pf.escrituras(), [])
        self.assertIn("OPERACIÓN PROPUESTA", self.texto())             # hubo vista previa de cuenta y operación
        self.assertIn("única cuenta elegida", self.texto())
        self.assertIn("Sin confirmación", self.texto())

    def test_recorrido_completo_contra_el_doble(self):
        self.assertEqual(self.correr(), 0, self.texto()[-1500:])
        salida = self.texto()
        for paso in prueba_sandbox.PASOS:
            self.assertRegex(salida, rf"OK\s+{paso}")
        escrituras = [(s["metodo"], s["ruta"].rsplit("/", 1)[-1]) for s in self.pf.escrituras()]
        self.assertEqual(escrituras, [("POST", "orders"), ("POST", "close")])      # una apertura y un cierre
        cuerpo = self.entradas_enviadas()[0]["cuerpo"]
        self.assertLessEqual(D(str(cuerpo["size"])) * 100020, 2500)
        self.assertTrue(cuerpo["stop_loss_price"] and cuerpo["take_profit_price"])
        self.assertEqual([p["status"] for p in self.pf.posiciones.values()], ["closed"])
        self.assertEqual([o for o in self.pf.ordenes.values() if o["status"] in ("pending", "resting")], [])
        self.assertIn("no demuestra rentabilidad", salida)
        self.assertNotIn("FICTICIA", salida)
        # Con un doble no hay evidencia: no sirve para habilitar Live.
        self.assertIn("Sin valor de evidencia", salida)
        evidencias = Evidencias.abrir(self.estado, self.reloj)
        self.addCleanup(evidencias.cerrar)
        self.assertIsNone(evidencias.vigente(SANDBOX_COMPLETA))
        libro = Libro.abrir(self.estado, "sandbox", CUENTA, self.reloj)
        self.addCleanup(libro.cerrar)
        self.assertEqual((libro.bloqueos(), libro.intencion_viva()), ({}, None))

    def test_si_falla_un_paso_informa_que_quedo_pendiente(self):
        pf = self.plataforma_de(SANDBOX)
        pf.sin_salidas = True
        pf.rechazar_restablecer = True
        for _ in range(12):
            pf.fallar("POST", "/v1/positions/", "http", estado=503)    # tampoco se puede cerrar
        self.assertEqual(self.correr(pf=pf), 2)
        salida = self.texto()
        self.assertRegex(salida, r"OK\s+Apertura protegida")
        self.assertRegex(salida, r"FALLÓ\s+Salidas nativas confirmadas")
        self.assertRegex(salida, r"NO EJECUTADO\s+Cierre")
        self.assertIn("QUEDÓ PENDIENTE EN LA CUENTA DE SANDBOX", salida)
        self.assertIn("BTCUSDT", salida)
        self.assertEqual(len([p for p in pf.posiciones.values() if p["status"] == "open"]), 1)
        self.assertEqual(len(self.entradas_enviadas()), 1)             # no se volvió a abrir nada

    def test_no_corre_con_actividad_previa_en_la_cuenta(self):
        pf = self.plataforma_de(SANDBOX)
        pf.posicion_externa()
        self.assertEqual(self.correr(pf=pf), 2)
        self.assertEqual(pf.escrituras(), [])
        self.assertRegex(self.texto(), r"FALLÓ\s+Diagnóstico sin bloqueos")


if __name__ == "__main__":
    unittest.main()
