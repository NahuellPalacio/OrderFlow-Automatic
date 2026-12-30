"""Lanzador del escáner. Sin red: el catálogo, la sesión de Codex y la consola son dobles."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import agente
import catalogo
import escaner
import iniciar
import iniciar_escaner
import instrumentos
import simulacion

BASE = Path(__file__).parent
SANDBOX = lambda: {"origen": "sandbox", "mercados": simulacion.catalogo_simulado(9, otras_clases=True), "avisos": []}
CHATGPT = subprocess.CompletedProcess(["cli"], 0, "", "Logged in using ChatGPT\n")


class Consola:
    def __init__(self, *respuestas):
        self.respuestas, self.preguntas, self.salida = list(respuestas), [], []

    def entrada(self, texto):
        self.preguntas.append(texto)
        return self.respuestas.pop(0)

    def decir(self, texto=""):
        self.salida.append(str(texto))

    def texto(self):
        return "\n".join(self.salida)


class Lanzador(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(instrumentos.REGISTRO.clear)

    def preparar(self, consola, descargar=SANDBOX):
        return iniciar_escaner.preparar(consola.entrada, descargar, consola.decir, raiz=self.tmp.name)

    def test_cobertura_real_y_reconocimiento_sin_ia(self):
        c = Consola("", "a")
        plan = self.preparar(c)
        self.assertEqual((plan["consultas"], plan["modelo"], plan["origen"]["origen"]), (0, None, "sandbox"))
        self.assertEqual(sorted(m.simbolo for m in plan["mercados"] if m.apto), ["BNB", "BTC", "ETH", "NAS100", "SOL", "SP500", "XRP"])
        salida = c.texto()
        self.assertIn("Publicados 13  |  Aptos para simular entradas 7  |  Excluidos 6", salida)
        self.assertIn("Excluidos por clase sin verificar: 6", salida)
        self.assertIn("El catálogo no publica la clase de cada mercado", salida)
        self.assertIn("NAS100: apto", salida)
        self.assertIn("SIN ÓRDENES EXTERNAS", salida)
        self.assertIn("El puntaje no es una probabilidad", salida)
        self.assertNotIn("PRUEBA", salida)
        self.assertEqual(len(c.preguntas), 2)                      # nunca pide el modelo ni una clave

    def test_sin_catalogo_conserva_el_modo_manual_y_no_inventa_una_lista(self):
        def caido():
            raise catalogo.CatalogoNoDisponible("No se pudo leer el catálogo de sandbox (URLError).")
        c = Consola("")
        self.assertIsNone(self.preparar(c, caido))
        self.assertIn("Cobertura real del escáner: 0 mercados", c.texto())
        self.assertIn("El modo manual sigue disponible en las opciones 1 a 4", c.texto())
        self.assertEqual(instrumentos.REGISTRO, {})

    def test_catalogo_local_de_prueba_queda_identificado(self):
        c = Consola(f'"{BASE / "catalogo_prueba.json"}"', "A")
        plan = self.preparar(c, lambda: self.fail("no debe pedir el catálogo oficial"))
        self.assertEqual(plan["origen"]["origen"], "prueba_local")
        self.assertIn("Publicados 79  |  Aptos para simular entradas 7  |  Excluidos 72", c.texto())
        self.assertIn("CATÁLOGO LOCAL DE PRUEBA. No es el universo disponible", c.texto())
        sin_marca = Path(self.tmp.name) / "otro.json"
        sin_marca.write_text(json.dumps({"data": simulacion.catalogo_simulado(3)}), encoding="utf-8")
        self.assertIsNone(self.preparar(Consola(str(sin_marca))))

    def test_conserva_los_topes_y_la_sesion_de_chatgpt(self):
        for modo, n in (("B", 1), ("C", 6), ("d", 96)):
            with self.subTest(modo=modo), patch("agente.ejecutable", return_value=["codex"]), \
                    patch("agente.subprocess.run", return_value=CHATGPT) as cli:
                c = Consola("", modo, "", str(n))
                plan = self.preparar(c)
                self.assertEqual((plan["consultas"], plan["modelo"]), (n, "auto"))
                self.assertEqual(cli.call_args.args[0][1:], ["login", "status"])
                self.assertIn(f"Hasta {n} consultas a Codex, una por ciclo de 15 minutos", c.texto())
        with patch("agente.ejecutable", return_value=["codex"]), patch("agente.subprocess.run", return_value=CHATGPT):
            self.assertIsNone(self.preparar(Consola("", "C", "modelo-x", "5")))      # confirmación incorrecta
            self.assertRaises(ValueError, self.preparar, Consola("", "C", "--profile otra", "6"))
        self.assertIsNone(self.preparar(Consola("", "Z")))

    def test_sesion_con_clave_de_api_no_avanza(self):
        api = subprocess.CompletedProcess(["cli"], 0, "", "Logged in using an API key\n")
        with patch("agente.ejecutable", return_value=["codex"]), patch("agente.subprocess.run", return_value=api):
            c = Consola("", "B")
            self.assertRaises(agente.ErrorCodex, self.preparar, c)
            self.assertEqual(len(c.preguntas), 2)

    def test_ajustes_propios_y_cobertura_en_dos_etapas(self):
        (Path(self.tmp.name) / "escaner.json").write_text(
            '{"cupo_libros": 6, "peso_movimiento": 50, "peso_liquidez": 30, "peso_costo": 20, '
            '"clases_por_mercado": {"binance|SIM001USDT": "cripto", "binance|SIM002USDT": "cripto"}}', encoding="utf-8")
        c = Consola("", "A")
        plan = self.preparar(c)
        self.assertEqual((plan["ajustes"].cupo_libros, plan["ajustes"].peso_movimiento), (6, 50))
        self.assertEqual(sum(m.apto for m in plan["mercados"]), 9)                 # los dos verificados a mano
        self.assertIn("movimiento 50 %, liquidez 30 %, costo 20 %", c.texto())
        self.assertIn("Hay más aptos que lugares con libro (6)", c.texto())
        (Path(self.tmp.name) / "escaner.json").write_text('{"candidatos": 9}', encoding="utf-8")
        self.assertRaises(ValueError, self.preparar, Consola(""))

    def test_rechaza_una_clave_live_antes_de_conectar(self):
        plan = dict(mercados=[], descartes=[], ajustes=escaner.Ajustes(), consultas=0, modelo=None, origen={})
        with patch("iniciar_escaner.preparar", return_value=plan), patch("piloto.Registro") as registro:
            for clave in ("fp_live_nunca", "sk-otra", ""):
                self.assertRaises(ValueError, iniciar_escaner.conectar, lambda *a: clave, decir=lambda *a: None)
            registro.assert_not_called()

    def test_el_menu_ofrece_el_escaner_y_conserva_el_modo_manual(self):
        with patch("sys.argv", ["iniciar.py", "--opcion", "6"]), patch("iniciar_escaner.conectar") as escaner_, \
                patch("iniciar.conectar") as manual:
            self.assertEqual(iniciar.main(), 0)
            escaner_.assert_called_once_with(iniciar.terminal_privada)
            manual.assert_not_called()
        with patch("sys.argv", ["iniciar.py", "--opcion", "3"]), patch("iniciar_escaner.conectar") as escaner_, \
                patch("iniciar.conectar") as manual:
            iniciar.main()
            manual.assert_called_once_with("3")
            escaner_.assert_not_called()
        self.assertRaises(ValueError, iniciar.conectar, "6")       # el escáner no pasa por el camino manual


if __name__ == "__main__":
    unittest.main()
