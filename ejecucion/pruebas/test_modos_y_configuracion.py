"""Instalación limpia, reinicio o configuración incompleta: Live desarmado y cero escrituras."""
import json
from pathlib import Path
import tempfile
import unittest

from ejecucion import config as configuracion
from ejecucion.armado import (LIVE_LECTURA, SANDBOX_COMPLETA, Evidencias, armar_live, frase_de_armado,
                              requisitos_live)
from ejecucion.cliente import Autorizacion
from ejecucion.errores import ConfiguracionInvalida
from ejecucion.modos import LIVE, LIVE_READ_ONLY, LOCAL, SANDBOX, entorno_de, escribe
from ejecucion.transporte import TransporteHTTPS

from .base import CUENTA, Caso, config_de

RAIZ = Path(__file__).resolve().parents[2]


class Configuracion(unittest.TestCase):
    def carpeta(self, contenido=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        if contenido is not None:
            texto = contenido if isinstance(contenido, str) else json.dumps(contenido)
            (Path(tmp.name) / configuracion.NOMBRE).write_text(texto, encoding="utf-8")
        return tmp.name

    def test_instalacion_limpia_es_local_y_live_deshabilitado(self):
        c, aviso = configuracion.cargar_segura(self.carpeta())
        self.assertEqual((c.modo, aviso, c.live.habilitado, c.sandbox.habilitada), (LOCAL, None, False, False))
        self.assertFalse(c.live_habilitado(CUENTA))
        self.assertFalse(escribe(c.modo))

    def test_configuracion_incompleta_o_invalida_queda_en_local(self):
        for contenido in ({"modo": "LIVE"}, {"modo": "SANDBOX"}, "{no es json", {"modo": "REAL"},
                          {"modo": "LIVE", "cuenta_permitida": CUENTA, "clave": "x"}, [1, 2],
                          {"modo": "LIVE", "cuenta_permitida": CUENTA, "live": {"habilitado": "si"}},
                          {"modo": "SANDBOX", "cuenta_permitida": CUENTA, "limites": {"riesgo_usd": 10.5}}):
            with self.subTest(contenido=contenido):
                carpeta = self.carpeta(contenido)
                self.assertRaises(ConfiguracionInvalida, configuracion.cargar, carpeta)
                c, aviso = configuracion.cargar_segura(carpeta)
                self.assertEqual(c.modo, LOCAL)
                self.assertFalse(c.live.habilitado)
                self.assertTrue(aviso)

    def test_una_clave_en_la_configuracion_se_rechaza_sin_repetirla(self):
        carpeta = self.carpeta({"modo": "SANDBOX", "cuenta_permitida": "fp_test_FICTICIA_EN_ARCHIVO_0009"})
        with self.assertRaises(ConfiguracionInvalida) as ctx:
            configuracion.cargar(carpeta)
        self.assertNotIn("FICTICIA", str(ctx.exception))

    def test_los_limites_solo_se_pueden_endurecer(self):
        c = configuracion.interpretar({"modo": "SANDBOX", "cuenta_permitida": CUENTA, "limites": {
            "riesgo_usd": "50", "nocional_max_usd": "9000", "perdida_diaria_usd": "100", "reserva_usd": "5",
            "perdidas_consecutivas": 9}})
        self.assertEqual([str(x) for x in (c.limites.riesgo, c.limites.nocional, c.limites.perdida_dia,
                                           c.limites.reserva)], ["10", "2500", "30", "25"])
        self.assertEqual(c.limites.racha, 3)
        self.assertEqual(len(c.avisos), 4)
        c = configuracion.interpretar({"modo": "SANDBOX", "cuenta_permitida": CUENTA, "limites": {
            "riesgo_usd": "5", "nocional_max_usd": "1000", "reserva_usd": "40", "perdidas_consecutivas": 2}})
        self.assertEqual([str(x) for x in (c.limites.riesgo, c.limites.nocional, c.limites.reserva)],
                         ["5", "1000", "40"])
        self.assertEqual((c.limites.racha, c.limites.posiciones), (2, 1))

    def test_volver_a_local_apaga_live_y_conserva_el_resto(self):
        carpeta = self.carpeta({"modo": "LIVE", "cuenta_permitida": CUENTA, "nivel_declarado": 2,
                                "live": {"habilitado": True, "habilitado_para_cuenta": CUENTA}})
        self.assertTrue(configuracion.cargar(carpeta).live_habilitado(CUENTA))
        self.assertTrue(configuracion.volver_a_local(carpeta))
        c = configuracion.cargar(carpeta)
        self.assertEqual((c.modo, c.live.habilitado, c.live.habilitado_para_cuenta, c.nivel_declarado),
                         (LOCAL, False, "", 2))
        self.assertFalse(configuracion.volver_a_local(self.carpeta()))

    def test_habilitacion_de_live_atada_a_la_cuenta(self):
        c = config_de(LIVE)
        self.assertTrue(c.live_habilitado(CUENTA))
        self.assertFalse(c.live_habilitado("otra-cuenta"))
        otra = configuracion.interpretar({"modo": "LIVE", "cuenta_permitida": "cta-nueva", "nivel_declarado": 1,
                                          "live": {"habilitado": True, "habilitado_para_cuenta": CUENTA}})
        self.assertFalse(otra.live_habilitado("cta-nueva"))      # cambiar de cuenta deshabilita
        self.assertFalse(config_de(SANDBOX, live={"habilitado": True, "habilitado_para_cuenta": CUENTA})
                         .live_habilitado(CUENTA))               # aprobar Sandbox no habilita Live

    def test_el_ejemplo_entregado_es_local_y_no_trae_secretos(self):
        dato = json.loads((RAIZ / "ejecucion.ejemplo.json").read_text(encoding="utf-8"))
        c = configuracion.interpretar(dato)
        self.assertEqual((c.modo, c.live.habilitado, c.sandbox.habilitada, c.cuenta_permitida),
                         (LOCAL, False, False, ""))
        self.assertFalse((RAIZ / configuracion.NOMBRE).exists() and
                         configuracion.cargar_segura(RAIZ)[0].modo != LOCAL,
                         "Al entregar, el único modo activo debe ser LOCAL")

    def test_entornos_separados(self):
        sb, lv = entorno_de(SANDBOX), entorno_de(LIVE)
        self.assertEqual((sb.host, sb.prefijo, sb.api), ("sandbox.myfundedperpetuals.com", "fp_test_", "test"))
        self.assertEqual((lv.host, lv.prefijo, lv.api), ("developers.myfundedperpetuals.com", "fp_live_", "live"))
        self.assertEqual(sb.flujo, "wss://account-stream.myfundedperpetuals.com/v1/sandbox/stream")
        self.assertEqual(lv.flujo, "wss://account-stream.myfundedperpetuals.com/v1/stream")
        self.assertIs(entorno_de(LIVE_READ_ONLY), lv)
        self.assertRaises(ValueError, entorno_de, LOCAL)


class LiveDesarmado(Caso):
    def evidencias(self):
        ev = Evidencias.abrir(self.estado, self.reloj)
        self.addCleanup(ev.cerrar)
        return ev

    def test_sesion_live_nueva_no_abre_y_no_escribe(self):
        self.montar(LIVE, armado=False)
        self.assertEqual(self.libro.bloqueos(), {})
        resultado = self.entrar()
        self.assertEqual(resultado["estado"], "VETADA")
        self.assertIn("sin armar", resultado["motivo"])
        self.assertEqual(self.pf.escrituras(), [])
        self.assertEqual(self.ej.estado()["estado"], "DESARMADO")

    def test_el_reinicio_no_conserva_el_armado(self):
        self.montar(LIVE, armado=True)
        self.assertEqual(self.ej.estado()["estado"], "ARMADO")
        self.reiniciar()
        self.assertFalse(self.aut.abrir)
        self.assertEqual(self.ej.estado()["estado"], "DESARMADO")
        self.assertEqual(self.entrar()["estado"], "VETADA")
        self.assertEqual(self.pf.escrituras(), [])
        # Nada en el registro durable describe un estado armado que se pueda volver a cargar.
        columnas = {f[1] for tabla in ("riesgo", "bloqueos", "meta")
                    for f in self.libro._c.execute(f"PRAGMA table_info({tabla})")}
        self.assertFalse({c for c in columnas if "arm" in c})

    def test_sin_evidencias_no_se_puede_armar(self):
        ev = self.evidencias()
        config, aut = config_de(LIVE), Autorizacion(LIVE, CUENTA)
        preguntas = []
        armado, motivos = armar_live(config, ev, aut, CUENTA, "live", 1, (), preguntas.append)
        self.assertFalse(armado)
        self.assertEqual(len(motivos), 2)
        self.assertEqual(preguntas, [])                 # ni siquiera se ofrece la confirmación
        self.assertFalse(aut.abrir)

    def test_una_prueba_contra_el_doble_no_produce_evidencia(self):
        ev = self.evidencias()
        pf = self.plataforma_de(SANDBOX)
        self.assertFalse(ev.registrar(SANDBOX_COMPLETA, "sandbox", CUENTA, None, "con doble", pf))
        self.assertIsNone(ev.vigente(SANDBOX_COMPLETA))

    def con_evidencias(self):
        ev = self.evidencias()
        real = TransporteHTTPS()                         # no abre conexiones: solo identifica el transporte real
        self.assertTrue(ev.registrar(SANDBOX_COMPLETA, "sandbox", "cta-sandbox", None, "accesorio de prueba", real))
        self.assertTrue(ev.registrar(LIVE_LECTURA, "live", CUENTA, 1, "accesorio de prueba", real))
        return ev

    def test_armado_exige_la_frase_exacta_de_esta_sesion(self):
        ev, config = self.con_evidencias(), config_de(LIVE)
        self.assertEqual(requisitos_live(config, ev, CUENTA, 1), [])
        aut = Autorizacion(LIVE, CUENTA)
        for respuesta in ("", "si", "ARMAR LIVE", frase_de_armado(CUENTA, 2), frase_de_armado("otra-cuenta", 1)):
            armado, _ = armar_live(config, ev, aut, CUENTA, "live", 1, (), lambda _: respuesta)
            self.assertFalse(armado)
            self.assertFalse(aut.abrir)
        armado, motivos = armar_live(config, ev, aut, CUENTA, "live", 1, (), lambda _: frase_de_armado(CUENTA, 1))
        self.assertEqual((armado, motivos, aut.abrir, aut.nivel), (True, [], True, 1))

    def test_cada_requisito_bloquea_por_separado(self):
        ev = self.con_evidencias()
        aut = Autorizacion(LIVE, CUENTA)
        frase = lambda _: frase_de_armado(CUENTA, 1)
        casos = {
            "configuración de Sandbox": (config_de(SANDBOX), CUENTA, 1, ()),
            "Live sin habilitar": (config_de(LIVE, live={"habilitado": False}), CUENTA, 1, ()),
            "otro nivel": (config_de(LIVE), CUENTA, 2, ()),
            "nivel incierto": (config_de(LIVE), CUENTA, None, ()),
            "otra cuenta": (config_de(LIVE), "cta-distinta", 1, ()),
            "con bloqueos": (config_de(LIVE), CUENTA, 1, {"PAUSA_OPERADOR"}),
        }
        for nombre, (config, cuenta, nivel, bloqueos) in casos.items():
            with self.subTest(nombre):
                armado, motivos = armar_live(config, ev, aut, cuenta, "live", nivel, bloqueos, frase)
                self.assertFalse(armado)
                self.assertTrue(motivos)
                self.assertFalse(aut.abrir)
        self.assertFalse(armar_live(config_de(LIVE), ev, Autorizacion(SANDBOX, CUENTA), CUENTA, "sandbox", 1, (),
                                    frase)[0])

    def test_las_evidencias_vencen_y_dependen_de_la_cuenta_y_del_nivel(self):
        ev, config = self.con_evidencias(), config_de(LIVE)
        self.assertIsNone(ev.vigente(LIVE_LECTURA, CUENTA, 2))
        self.assertIsNone(ev.vigente(LIVE_LECTURA, "otra", 1))
        self.reloj.avanzar(24 * 3600 + 1)
        self.assertEqual(len(requisitos_live(config, ev, CUENTA, 1)), 1)     # venció la lectura de 24 horas
        self.reloj.avanzar(30 * 86400)
        self.assertEqual(len(requisitos_live(config, ev, CUENTA, 1)), 2)

    def test_desarmar_conserva_la_capacidad_de_reducir(self):
        aut = Autorizacion(LIVE, CUENTA, nivel=1, abrir=True, reducir=True)
        self.assertTrue(aut.desarmar("prueba"))
        self.assertEqual((aut.abrir, aut.reducir), (False, True))
        self.assertIn("DESARMADO", aut.describir())


if __name__ == "__main__":
    unittest.main()
