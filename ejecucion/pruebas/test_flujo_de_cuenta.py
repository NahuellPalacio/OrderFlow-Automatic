"""Corte de red, secuencia perdida, stream silencioso o replay incompleto:
nuevas entradas bloqueadas hasta conciliar."""
import unittest

from ejecucion.errores import DestinoNoPermitido
from ejecucion.flujo import FlujoCuenta, ProcesadorFlujo, ReinicioDeFlujo
from ejecucion.modos import ENTORNO_LIVE, ENTORNO_SANDBOX
from ejecucion.secretos import Secreto

from .base import CUENTA, Caso
from .plataforma_falsa import CLAVE_LIVE, CLAVE_TEST, ConexionFalsa


class Secuencia(Caso):
    def test_sin_estado_completo_no_hay_entradas(self):
        self.montar()
        self.flujo.al_conectar(False)
        self.assertIs(self.ej.flujo_ok, False)
        self.assertIn("FLUJO", self.libro.bloqueos())
        self.assertEqual(self.entrar()["estado"], "VETADA")
        self.assertEqual(self.entradas_enviadas(), [])
        self.pf.saludo()
        self.entregar()
        self.assertIs(self.ej.flujo_ok, True)
        self.assertEqual(self.libro.bloqueos(), {})
        cursor = self.libro.cursor()
        self.assertEqual((cursor["stream_id"], cursor["last_seq"]), ("flujo-1", 2))

    def test_hueco_de_secuencia_bloquea_hasta_recibir_un_snapshot(self):
        self.montar()
        self.conectar()
        self.entrar()
        frames = self.pf.drenar()
        perdido = next(f for f in frames if f["type"] == "fill")
        with self.assertRaises(ReinicioDeFlujo):
            for frame in frames:
                if frame is not perdido:                # se pierde el fill en el camino
                    self.flujo.procesar(frame)
        self.assertIs(self.ej.flujo_ok, False)
        self.assertIn("Hueco de secuencia", self.ej.flujo_causa)
        self.assertIn("FLUJO", self.libro.bloqueos())
        self.assertEqual(self.flujo.consulta_de_reanudacion(), {})      # no reanuda: pide el estado completo
        self.assertEqual(self.de_tipo("EJ_FLUJO")[-1]["estado"], "SIN_COHERENCIA")
        # Conexión nueva: snapshot completo y fills recuperados del histórico paginado.
        self.conectar(nuevo_flujo=True)
        self.assertIs(self.ej.flujo_ok, True)
        i = self.viva()
        self.assertEqual(i["estado"], "PROTEGIDA")
        self.assertEqual(len(self.libro.fills(i["id"], "ENTRADA")), 1)
        self.assertNotIn("FLUJO", self.libro.bloqueos())
        self.assertTrue(self.pf.enviadas("GET", "/v1/fills"))

    def test_frames_repetidos_no_se_procesan_dos_veces(self):
        self.montar()
        self.conectar()
        self.entrar()
        frames = self.pf.drenar()
        for frame in frames + frames:
            self.flujo.procesar(frame)
        self.assertEqual(self.tipos().count("EJ_FILL_TOTAL"), 1)
        self.assertEqual(self.tipos().count("EJ_PROTECCION"), 1)
        self.assertEqual(self.flujo.last_seq, frames[-1]["seq"])

    def test_flujo_silencioso(self):
        self.montar()
        self.conectar()
        self.reloj.avanzar(44)
        self.assertFalse(self.flujo.verificar_silencio())
        self.pf.latido()
        self.entregar()
        self.reloj.avanzar(44)
        self.assertFalse(self.flujo.verificar_silencio())                # el latido cuenta como señal de vida
        self.reloj.avanzar(2)
        self.assertTrue(self.flujo.verificar_silencio())
        self.assertIn("silencioso", self.ej.flujo_causa)
        self.assertEqual(self.entrar()["estado"], "VETADA")
        self.assertEqual(self.entradas_enviadas(), [])

    def test_origen_de_la_plataforma_reconectando(self):
        self.montar()
        self.conectar()
        self.pf.latido(conectado=False)
        self.entregar()
        self.assertIs(self.ej.flujo_ok, False)
        self.assertEqual(self.entrar()["estado"], "VETADA")
        self.pf.latido(conectado=True)
        self.entregar()
        self.assertIs(self.ej.flujo_ok, True)

    def test_reanudacion_con_cursor_persistido(self):
        self.montar()
        self.conectar()
        self.entrar()
        self.entregar()
        consulta = self.flujo.consulta_de_reanudacion()
        self.assertEqual(consulta["resume"], "flujo-1")
        self.assertEqual(int(consulta["last_seq"]), self.pf.seq)
        self.assertTrue(int(consulta["since"]) > 0)
        nuevo = ProcesadorFlujo(self.ej, self.libro, ENTORNO_SANDBOX, CUENTA, self.reloj)   # otro proceso
        self.assertEqual(nuevo.consulta_de_reanudacion(), consulta)
        nuevo.al_conectar(True)
        self.assertIs(self.ej.flujo_ok, False)
        self.pf.saludo(reanudado=True)
        self.pf.disparar("take_profit")                                   # llega después de reanudar
        for frame in self.pf.drenar():
            nuevo.procesar(frame)
        self.assertIs(self.ej.flujo_ok, True)
        self.assertEqual(self.de_tipo("EJ_CIERRE")[-1]["estado"], "CONFIRMADO")

    def test_replay_incompleto_sin_historico_sigue_bloqueado(self):
        self.montar()
        self.conectar()
        self.entrar()
        self.pf.drenar()                                                  # se pierde todo lo ocurrido
        self.flujo.olvidar()
        self.flujo.al_conectar(False)
        for _ in range(6):
            self.pf.fallar("GET", "/v1/fills", "caer")                    # y el histórico no responde
        self.pf.saludo(nuevo_flujo=True)
        frames = self.pf.drenar()
        frames[-1]["replay"] = {"complete": False, "window_exceeded": True, "incomplete_accounts": [CUENTA]}
        for frame in frames:
            self.flujo.procesar(frame)
        self.assertIs(self.ej.flujo_ok, False)
        self.assertIn("Replay incompleto", self.ej.flujo_causa)
        self.assertIn("FLUJO", self.libro.bloqueos())
        self.pf.fallas.clear()
        self.conectar(nuevo_flujo=True)                                   # con el histórico disponible, concilia
        self.assertIs(self.ej.flujo_ok, True)
        self.assertEqual(self.viva()["estado"], "PROTEGIDA")

    def test_replay_marcado_no_duplica(self):
        self.montar()
        self.conectar()
        self.entrar()
        frames = self.pf.drenar()
        for frame in frames:
            self.flujo.procesar(frame)
        fills = self.libro.fills()
        repetido = dict(next(f for f in frames if f["type"] == "fill"), seq=self.pf.seq + 1, replay=True)
        self.flujo.procesar(repetido)
        self.assertEqual(self.libro.fills(), fills)

    def test_otro_entorno_en_el_hello_es_fatal(self):
        self.montar()
        self.flujo.al_conectar(False)
        self.assertRaises(DestinoNoPermitido, self.flujo.procesar,
                          {"type": "hello", "stream_id": "x", "environment": "live", "resumed": False})
        self.assertIs(self.ej.flujo_ok, False)

    def test_cuenta_fuera_del_alcance_o_ajena(self):
        self.montar()
        self.flujo.al_conectar(False)
        self.pf.saludo()
        frames = self.pf.drenar()
        ajeno = dict(frames[1], account_id="cta-ajena")
        for frame in (frames[0], ajeno, frames[2]):
            self.flujo.procesar(frame)
        self.assertIs(self.ej.flujo_ok, False)                            # el flujo no informó la cuenta permitida
        self.assertEqual(self.flujo.otras_cuentas, {"cta-ajena"})
        self.setUp()
        self.montar()
        self.conectar()
        self.pf._frame("account", "removed")
        self.entregar()
        self.assertIs(self.ej.flujo_ok, False)

    def test_snapshot_de_resincronizacion_reemplaza_el_estado(self):
        self.montar()
        self.conectar()
        self.pf.sin_eventos = True                                        # la plataforma no emitió los eventos
        self.entrar()
        self.pf.sin_eventos = False
        self.assertEqual(self.viva()["estado"], "ACEPTADA")
        self.pf.instantanea("resync")                                     # y manda el estado completo
        self.entregar()
        self.assertEqual(self.viva()["estado"], "PROTEGIDA")
        self.assertEqual(len(self.ej.posiciones), 1)


class Conexion(Caso):
    def flujo_real(self, plataforma, conexiones):
        def abrir(url, clave):
            self.urls.append(url)
            conexion = ConexionFalsa(plataforma, self.reloj)
            conexiones.append(conexion)
            return conexion
        self.urls = []
        return FlujoCuenta(ENTORNO_SANDBOX, Secreto(CLAVE_TEST), self.flujo, abrir, self.reloj, self.esperar)

    def test_reconecta_y_reanuda_tras_un_corte(self):
        self.montar()
        conexiones = []
        flujo = self.flujo_real(self.pf, conexiones)
        self.pf.saludo()
        pasos = []

        def entre_frames():
            pasos.append(1)
            if len(pasos) == 4:
                conexiones[-1].codigo_de_cierre = 1006                    # corte de red
            if len(pasos) == 5:
                self.assertIs(self.ej.flujo_ok, False)                    # bloqueado mientras no hay flujo
                self.pf.saludo(reanudado=True)
            if len(pasos) >= 9:
                flujo.detener()

        flujo.correr(entre_frames)
        self.assertEqual(flujo.conexiones, 2)
        self.assertEqual(self.urls[0], ENTORNO_SANDBOX.flujo)
        self.assertIn("resume=flujo-1", self.urls[1])
        self.assertIn("last_seq=2", self.urls[1])
        self.assertNotIn("fp_test_", "".join(self.urls))                  # la clave nunca viaja en la URL
        self.assertTrue(all(c.cerrada for c in conexiones))

    def test_cierre_4001_no_reintenta_la_clave(self):
        self.montar()
        conexiones = []
        flujo = self.flujo_real(self.pf, conexiones)
        self.pf.saludo()

        def entre_frames():
            conexiones[-1].codigo_de_cierre = 4001

        flujo.correr(entre_frames)
        self.assertEqual(flujo.conexiones, 1)
        self.assertIn("clave revocada", flujo.fatal)
        self.assertIs(self.ej.flujo_ok, False)

    def test_clave_de_otro_entorno_no_abre_el_canal(self):
        self.montar()
        self.assertRaises(DestinoNoPermitido, FlujoCuenta, ENTORNO_LIVE, Secreto(CLAVE_TEST), self.flujo)
        self.assertRaises(DestinoNoPermitido, FlujoCuenta, ENTORNO_SANDBOX, Secreto(CLAVE_LIVE), self.flujo)


if __name__ == "__main__":
    unittest.main()
