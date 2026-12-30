"""Claves ficticias identificables: sin filtraciones a diario, errores, frontend o proceso de Codex."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import pickle
import subprocess
import unittest
from unittest.mock import patch

import agente
from ejecucion import consola
from ejecucion.diagnostico import diagnosticar, texto
from ejecucion.diario import DiarioSeguro, limpiar
from ejecucion.errores import ConfiguracionInvalida, ErrorEjecucion
from ejecucion.modos import ENTORNO_LIVE, ENTORNO_SANDBOX, SANDBOX
from ejecucion.secretos import Secreto, enmascarar, pedir_clave, redactar, validar_clave

from .base import CUENTA, Caso, config_de
from .plataforma_falsa import CLAVE_LIVE, CLAVE_LIVE_LECTURA, CLAVE_TEST

CLAVES = (CLAVE_TEST, CLAVE_LIVE, CLAVE_LIVE_LECTURA)
MARCAS = ("FICTICIA", "fp_test_F", "fp_live_F")


def sin_claves(prueba, texto_, donde):
    for marca in MARCAS:
        prueba.assertNotIn(marca, texto_, f"Clave filtrada en {donde}")


class Envoltorio(unittest.TestCase):
    def test_un_secreto_no_se_imprime_ni_se_serializa(self):
        s = Secreto(CLAVE_TEST)
        for forma in (repr(s), str(s), f"{s}", "%s" % s, format(s), repr([s]), repr({"k": s})):
            sin_claves(self, forma, "representación")
        self.assertRaises(TypeError, pickle.dumps, s)
        self.assertRaises(TypeError, json.dumps, {"clave": s})
        self.assertRaises(AttributeError, setattr, s, "otro", 1)
        self.assertFalse(hasattr(s, "__dict__"))
        self.assertEqual(s.prefijo, "fp_test_")

    def test_redaccion(self):
        crudo = (f'Authorization: Bearer {CLAVE_LIVE} y {{"k":"{CLAVE_TEST}"}} mfp_partner_FICTICIA_9 '
                 f"bearer {CLAVE_LIVE_LECTURA}")
        limpio = redactar(crudo)
        sin_claves(self, limpio, "texto redactado")
        self.assertIn("Bearer [oculto]", limpio)
        self.assertIn("fp_test_[oculto]", limpio)
        self.assertEqual(redactar(f"clave {CLAVE_LIVE} suelta"), "clave fp_live_[oculto] suelta")
        self.assertEqual(json.loads(redactar(json.dumps({"a": CLAVE_TEST, "b": [f"Bearer {CLAVE_LIVE}"]})))["a"],
                         "fp_test_[oculto]")
        self.assertEqual(enmascarar("cta-prueba-0001"), "····0001")
        self.assertNotIn("prueba", enmascarar("cta-prueba-0001"))

    def test_validacion_por_entorno(self):
        self.assertEqual(validar_clave(CLAVE_TEST, ENTORNO_SANDBOX).prefijo, "fp_test_")
        for clave, entorno in ((CLAVE_LIVE, ENTORNO_SANDBOX), (CLAVE_TEST, ENTORNO_LIVE), ("", ENTORNO_LIVE),
                               ("fp_live_corta", ENTORNO_LIVE), (CLAVE_LIVE + " x", ENTORNO_LIVE),
                               ("mfp_partner_FICTICIA_0001", ENTORNO_LIVE), (None, ENTORNO_SANDBOX)):
            with self.assertRaises(ConfiguracionInvalida) as ctx:
                validar_clave(clave, entorno)
            sin_claves(self, str(ctx.exception), "error de validación")

    def test_la_clave_no_se_lee_del_entorno_ni_sin_terminal(self):
        with patch.dict(os.environ, {"MFP_TEST_KEY": CLAVE_TEST, "MFP_LIVE_KEY": CLAVE_LIVE}), \
                patch("sys.stdin.isatty", return_value=False):
            self.assertRaises(ConfiguracionInvalida, pedir_clave, "Clave", ENTORNO_SANDBOX)
        self.assertEqual(pedir_clave("Clave", ENTORNO_SANDBOX, lambda _: CLAVE_TEST).revelar(), CLAVE_TEST)


class SinFiltraciones(Caso):
    def recorrido_completo(self):
        """Ciclo con fallas en el medio, para que también haya errores y recuperaciones."""
        self.montar()
        self.conectar()
        self.pf.fallar("POST", "/v1/orders", "perder")
        self.entrar()
        self.entregar()
        self.pf.fallar("POST", "/v1/positions/", "http", estado=503)
        self.ej.cerrar_y_bloquear("sandbox", CUENTA)
        self.entregar()
        self.reloj.avanzar(200)
        self.pf.fallar("POST", "/v1/orders", "http", estado=401, codigo="invalid_api_key",
                       extra={"message": f"clave {CLAVE_TEST} inválida"})
        self.ej.levantar(["CIERRE_Y_BLOQUEO"])
        self.entrar(mercado="NAS100")

    def test_diario_registro_y_estado_sin_claves(self):
        self.recorrido_completo()
        self.assertTrue(any(s["cabeceras"].get("Authorization") == f"Bearer {CLAVE_TEST}"
                            for s in self.pf.solicitudes))             # la clave sí viajó, solo en la cabecera
        sin_claves(self, json.dumps(self.eventos, default=str), "diario")
        sin_claves(self, json.dumps(self.ej.estado(), default=str), "estado")
        self.libro.cerrar()
        for archivo in Path(self.estado).rglob("*"):
            if archivo.is_file():
                datos = archivo.read_bytes()
                for marca in MARCAS:
                    self.assertNotIn(marca.encode(), datos, f"Clave en {archivo.name}")
        self.libro = type(self.libro).abrir(self.estado, "sandbox", CUENTA, self.reloj)
        self.addCleanup(self.libro.cerrar)
        for fila in self.libro.operaciones():
            sin_claves(self, json.dumps(fila, default=str), "operación guardada")
            self.assertNotIn("Authorization", fila["cuerpo"] or "")

    def test_el_mensaje_de_la_plataforma_se_redacta(self):
        self.recorrido_completo()
        veto = self.de_tipo("EJ_VETO")[-1]
        self.assertEqual(veto["codigo"], "invalid_api_key")
        self.assertIn("fp_test_[oculto]", veto["motivo"])

    def test_errores_y_trazas_sin_claves(self):
        pf = self.plataforma_de(SANDBOX)
        cliente = self.cliente_de(SANDBOX, pf)
        cliente.fijar_cuenta(CUENTA)
        for accion in (dict(accion="caer"), dict(accion="silencio"), dict(accion="http", estado=401),
                       dict(accion="http", estado=500), dict(accion="redirigir"), dict(accion="parcial")):
            pf.fallar("GET", "/v1/positions", **accion)
            with self.assertRaises(ErrorEjecucion) as ctx:
                cliente.posiciones()
            error = ctx.exception
            sin_claves(self, f"{error!r} {error} {error.args} {vars(error)}", "excepción")
            self.assertIsNone(error.__cause__)
        sin_claves(self, repr(vars(cliente)), "atributos del cliente")

    def test_un_transporte_que_falla_no_arrastra_las_cabeceras(self):
        class Roto:
            def enviar(self, metodo, host, ruta, cabeceras, cuerpo=None, timeout=15):
                if "Authorization" in cabeceras:
                    raise RuntimeError(f"fallo con cabeceras {cabeceras}")
                return __import__("ejecucion.transporte", fromlist=["Respuesta"]).Respuesta(
                    200, {}, b'{"data":{"environment":"test"}}')
        cliente = self.cliente_de(SANDBOX, Roto())
        with self.assertRaises(ErrorEjecucion) as ctx:
            cliente.cuentas()
        sin_claves(self, f"{ctx.exception!r} {ctx.exception}", "excepción del transporte")
        self.assertIsNone(ctx.exception.__cause__)

    def test_diario_seguro_redacta_aunque_alguien_se_equivoque(self):
        escritos, mostrados = [], []
        diario = DiarioSeguro(escritos.append, mostrados.append)
        diario({"tipo": "EJ_VETO", "motivo": f"rechazo con {CLAVE_LIVE}", "anidado": {"x": [f"Bearer {CLAVE_TEST}"]}})
        sin_claves(self, json.dumps(escritos) + "".join(mostrados), "diario seguro")
        self.assertEqual(limpiar({"a": CLAVE_TEST})["a"], "fp_test_[oculto]")

    def test_diagnostico_y_consola_sin_claves_ni_cuenta_completa(self):
        pf = self.plataforma_de(SANDBOX)
        cliente = self.cliente_de(SANDBOX, pf)
        informe = diagnosticar(cliente, config_de(SANDBOX), SANDBOX, self.reloj)
        salida = texto(informe) + json.dumps(informe, default=str)
        sin_claves(self, salida, "diagnóstico")
        self.assertNotIn(CUENTA, texto(informe))
        self.assertIn("····0001", texto(informe))
        self.assertTrue(all(s["metodo"] == "GET" for s in pf.solicitudes))
        lineas = []
        consola.diagnostico(config_de(SANDBOX), estado=self.estado, pedir=lambda *_: Secreto(CLAVE_TEST),
                            mostrar=lineas.append, transporte=pf, reloj=self.reloj)
        sin_claves(self, "\n".join(lineas), "consola")
        self.assertNotIn(CUENTA, "\n".join(lineas))

    def test_el_frontend_recibe_solo_eventos_ya_redactados(self):
        """El panel lee el diario. Lo que llega al navegador es lo que se escribió, sin claves."""
        self.recorrido_completo()
        lineas = []
        escribir = DiarioSeguro(lambda e: lineas.append(json.dumps(e, ensure_ascii=False)), None)
        for evento in self.eventos:
            escribir(evento)
        contenido = "\n".join(lineas)
        sin_claves(self, contenido, "diario que lee el panel")
        self.assertNotIn(CUENTA, contenido)                             # la cuenta va enmascarada
        self.assertTrue(all(json.loads(l)["cuenta"] == "····0001" for l in lineas))


@patch("agente.ejecutable", return_value=["codex"])
class ProcesoDeCodex(unittest.TestCase):
    def test_codex_no_hereda_claves_ni_las_recibe_en_el_prompt(self, binario):
        vistos = []

        def falso(args, **kw):
            vistos.append((args, kw))
            if args[1] == "login":
                return subprocess.CompletedProcess(args, 0, "Logged in using ChatGPT\n", "")
            Path(args[args.index("--output-last-message") + 1]).write_text(
                json.dumps(agente.propuesta()), encoding="utf-8")
            return subprocess.CompletedProcess(args, 0, "", "")

        contexto = dict(mercados={"NAS100": []}, cuenta={"posicion": None, "equity": "5000.00"})
        entorno = {"MFP_TEST_KEY": CLAVE_TEST, "MFP_LIVE_KEY": CLAVE_LIVE, "FP_API_KEY": CLAVE_LIVE,
                   "ASCENTLAB_CLAVE": CLAVE_LIVE_LECTURA, "OPENAI_API_KEY": "sk-FICTICIA"}
        with patch("agente.subprocess.run", side_effect=falso), patch.dict(os.environ, entorno):
            agente.Codex("auto", 1)(contexto)
        self.assertEqual(len(vistos), 2)
        for args, kw in vistos:
            sin_claves(self, json.dumps(kw["env"]) + " ".join(map(str, args)) + str(kw.get("input")), "Codex")
            self.assertFalse(set(entorno) & set(kw["env"]))

    def test_el_paquete_de_ejecucion_no_guarda_ni_lee_claves_del_disco(self, binario):
        raiz = Path(__file__).resolve().parents[1]
        fuente = "\n".join(p.read_text(encoding="utf-8") for p in raiz.glob("*.py"))
        self.assertNotIn("os.environ.get(", fuente)                    # ninguna clave sale del entorno
        self.assertNotIn("keyring", fuente)
        usos = {p.name: p.read_text(encoding="utf-8").count(".revelar()") for p in raiz.glob("*.py")}
        self.assertEqual({k: v for k, v in usos.items() if v},
                         {"cliente.py": 1, "flujo.py": 1, "consola.py": 2})   # cabecera REST, upgrade y precios

if __name__ == "__main__":
    unittest.main()
