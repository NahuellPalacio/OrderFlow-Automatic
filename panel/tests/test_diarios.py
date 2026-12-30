"""Lectura de diarios sin red, sin Codex y solo sobre carpetas temporales."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from servidor import diarios
from servidor.diarios import Almacen, SesionDesconocida, cuerpo_json, leer_tramo
from servidor.reglas import leer_reglas

PANEL = Path(__file__).resolve().parent.parent
RAIZ = PANEL.parent
ESCENARIOS = PANEL / "web" / "src" / "pruebas" / "escenarios"


def linea(**campos):
    return (json.dumps(campos, ensure_ascii=False) + "\n").encode("utf-8")


def numeros(tramo):
    return [n for n, _, _ in tramo["eventos"]]


def huella_arbol(carpeta):
    h = hashlib.sha256()
    for ruta in sorted(Path(carpeta).rglob("*")):
        info = ruta.stat()
        h.update(f"{ruta.relative_to(carpeta)}|{info.st_size}|{info.st_mtime_ns}".encode())
        if ruta.is_file():
            h.update(ruta.read_bytes())
    return h.hexdigest()


class Carpeta(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.raiz = Path(tmp.name) / "resultados"
        self.raiz.mkdir()
        self.almacen = Almacen(self.raiz)

    def sesion(self, nombre, contenido=b""):
        carpeta = self.raiz / nombre
        carpeta.mkdir()
        archivo = carpeta / "diario.jsonl"
        archivo.write_bytes(contenido)
        return archivo


class Lectura(Carpeta):
    def test_caso_real_de_aceptacion(self):
        archivo = self.sesion("s1", (ESCENARIOS / "caso-real.jsonl").read_bytes())
        t = self.almacen.leer("s1")
        self.assertEqual(numeros(t), [1, 2, 3])
        self.assertEqual((t["bytes_parciales"], t["advertencias"], t["reinicio"]), (0, [], False))
        cuerpo = json.loads(cuerpo_json(t))
        d = cuerpo["eventos"][1]["evento"]
        self.assertEqual(d["decision"]["accion"], "SHORT")
        self.assertIn("máximos y mínimos descendentes", d["decision"]["fundamento"])
        self.assertTrue(d["solo_lectura"])
        self.assertEqual(cuerpo["eventos"][2]["evento"]["estado"], "IA_VERIFICADA")
        self.assertEqual(cuerpo["tamano"], archivo.stat().st_size)

    def test_linea_parcial_espera_al_proximo_ciclo(self):
        completa = linea(tipo="MARCAS", utc="2026-01-01T00:00:00Z", precios={})
        archivo = self.sesion("s1", linea(tipo="COMIENZO") + completa[:20])
        t1 = self.almacen.leer("s1")
        self.assertEqual(numeros(t1), [1])
        self.assertEqual(t1["bytes_parciales"], 20)
        self.assertEqual(numeros(self.almacen.leer("s1", t1["cursor"])), [])
        with archivo.open("ab") as f:
            f.write(completa[20:])
        t2 = self.almacen.leer("s1", t1["cursor"])
        self.assertEqual(numeros(t2), [2])
        self.assertEqual(t2["eventos"][0][2]["tipo"], "MARCAS")
        self.assertEqual((t2["bytes_parciales"], t2["advertencias"]), (0, []))

    def test_caracter_multibyte_partido_no_se_pierde(self):
        completa = linea(tipo="DECISION", decision={"fundamento": "mínimo de la ventana"})
        corte = completa.index("í".encode()) + 1
        archivo = self.sesion("s1", completa[:corte])
        t1 = self.almacen.leer("s1")
        self.assertEqual((numeros(t1), t1["advertencias"]), ([], []))
        with archivo.open("ab") as f:
            f.write(completa[corte:])
        t2 = self.almacen.leer("s1", t1["cursor"])
        self.assertEqual(t2["eventos"][0][2]["decision"]["fundamento"], "mínimo de la ventana")

    def test_linea_corrupta_completa_advierte_y_continua(self):
        self.sesion("s1", linea(tipo="COMIENZO") + b'{"tipo": "DECISION", "decision": \n'
                    + b"[1, 2]\n" + b"\xff\xfe\n" + b'{"tipo": "X", "v": NaN}\n' + linea(tipo="RESUMEN"))
        t = self.almacen.leer("s1")
        self.assertEqual(numeros(t), [1, 6])
        self.assertEqual([a["linea"] for a in t["advertencias"]], [2, 3, 4, 5])
        for aviso in t["advertencias"]:
            self.assertNotIn("DECISION", aviso["motivo"])
        json.loads(cuerpo_json(t))

    def test_reconexion_sin_duplicados(self):
        archivo = self.sesion("s1", linea(tipo="COMIENZO") + linea(tipo="DECISION"))
        t1 = self.almacen.leer("s1")
        with archivo.open("ab") as f:
            f.write(linea(tipo="MARCAS") + linea(tipo="RESUMEN"))
        # La respuesta se pierde y el cliente repite el pedido con el mismo cursor.
        perdida = self.almacen.leer("s1", t1["cursor"])
        repetida = self.almacen.leer("s1", t1["cursor"])
        self.assertEqual(numeros(perdida), [3, 4])
        self.assertEqual(numeros(repetida), [3, 4])
        self.assertEqual(perdida["cursor"], repetida["cursor"])
        self.assertEqual(numeros(self.almacen.leer("s1", repetida["cursor"])), [])
        self.assertEqual(numeros(t1) + numeros(repetida), [1, 2, 3, 4])

    def test_archivo_truncado_reinicia(self):
        archivo = self.sesion("s1", linea(tipo="COMIENZO") + linea(tipo="DECISION") + linea(tipo="MARCAS"))
        t1 = self.almacen.leer("s1")
        archivo.write_bytes(linea(tipo="COMIENZO"))
        t2 = self.almacen.leer("s1", t1["cursor"])
        self.assertTrue(t2["reinicio"])
        self.assertEqual(numeros(t2), [1])

    def test_archivo_reemplazado_reinicia(self):
        archivo = self.sesion("s1", linea(tipo="COMIENZO", modelo="a") + linea(tipo="DECISION"))
        t1 = self.almacen.leer("s1")
        archivo.write_bytes(linea(tipo="COMIENZO", modelo="b") + linea(tipo="DECISION")
                            + linea(tipo="RESUMEN"))
        t2 = self.almacen.leer("s1", t1["cursor"])
        self.assertTrue(t2["reinicio"])
        self.assertEqual(t2["motivo_reinicio"], "archivo reemplazado")
        self.assertEqual(numeros(t2), [1, 2, 3])
        self.assertEqual(t2["eventos"][0][2]["modelo"], "b")

    def test_archivo_recreado_reinicia(self):
        archivo = self.sesion("s1", linea(tipo="COMIENZO") + linea(tipo="DECISION", n=1))
        t1 = self.almacen.leer("s1")
        archivo.unlink()
        self.assertRaises(SesionDesconocida, self.almacen.leer, "s1", t1["cursor"])
        archivo.write_bytes(linea(tipo="CONFIG") + linea(tipo="DECISION", n=2) + linea(tipo="RESUMEN"))
        t2 = self.almacen.leer("s1", t1["cursor"])
        self.assertTrue(t2["reinicio"])
        self.assertEqual([e["tipo"] for _, _, e in t2["eventos"]], ["CONFIG", "DECISION", "RESUMEN"])

    def test_cursor_invalido_o_ajeno_reinicia(self):
        self.sesion("s1", linea(tipo="COMIENZO", modelo="a") + linea(tipo="DECISION"))
        self.sesion("s2", linea(tipo="COMIENZO", modelo="b") + linea(tipo="DECISION") + linea(tipo="X"))
        for malo in ("basura", "e30", "A" * 600):
            t = self.almacen.leer("s1", malo)
            self.assertTrue(t["reinicio"])
            self.assertEqual(numeros(t), [1, 2])
        ajeno = self.almacen.leer("s1")["cursor"]
        t = self.almacen.leer("s2", ajeno)
        self.assertTrue(t["reinicio"])
        self.assertEqual(numeros(t), [1, 2, 3])
        self.assertEqual(t["eventos"][0][2]["modelo"], "b")

    def test_cambio_entre_dos_sesiones(self):
        a = self.sesion("s1", linea(tipo="COMIENZO", modelo="a"))
        b = self.sesion("s2", linea(tipo="COMIENZO", modelo="b"))
        ca = self.almacen.leer("s1")["cursor"]
        cb = self.almacen.leer("s2")["cursor"]
        with a.open("ab") as f:
            f.write(linea(tipo="DECISION", de="a"))
        with b.open("ab") as f:
            f.write(linea(tipo="DECISION", de="b"))
        ta, tb = self.almacen.leer("s1", ca), self.almacen.leer("s2", cb)
        self.assertEqual((ta["sesion"], ta["eventos"][0][2]["de"]), ("s1", "a"))
        self.assertEqual((tb["sesion"], tb["eventos"][0][2]["de"]), ("s2", "b"))
        self.assertEqual((numeros(ta), numeros(tb)), ([2], [2]))

    def test_saltos_de_windows_bom_y_lineas_vacias(self):
        self.sesion("s1", b"\xef\xbb\xbf" + b'{"tipo": "CONFIG"}\r\n\r\n{"tipo": "RESUMEN"}\r\n')
        t = self.almacen.leer("s1")
        self.assertEqual((numeros(t), t["advertencias"]), ([1, 3], []))
        self.assertEqual(json.loads(cuerpo_json(t))["eventos"][0]["evento"], {"tipo": "CONFIG"})

    def test_eventos_desconocidos_se_conservan(self):
        self.sesion("s1", linea(tipo="TELEMETRIA_FUTURA", dato=[1, {"x": None}]) + linea(sin_tipo=True))
        t = self.almacen.leer("s1")
        self.assertEqual(t["eventos"][0][2]["dato"], [1, {"x": None}])
        self.assertEqual(numeros(t), [1, 2])

    def test_lectura_por_lotes_sin_perder_ni_repetir(self):
        ruta = self.sesion("s1", b"".join(linea(tipo="MARCAS", n=i) for i in range(200)))
        vistos, cursor, vueltas = [], None, 0
        while True:
            t = leer_tramo(ruta, cursor, max_lote=700)
            vistos += [e["n"] for _, _, e in t["eventos"]]
            cursor, vueltas = t["cursor"], vueltas + 1
            if not t["hay_mas"]:
                break
        self.assertEqual(vistos, list(range(200)))
        self.assertGreater(vueltas, 3)

    def test_linea_gigante_se_omite(self):
        with patch.object(diarios, "MAX_LINEA", 2000):
            gigante = linea(tipo="MARCAS", relleno="x" * 200000)
            archivo = self.sesion("s1", linea(tipo="COMIENZO") + gigante + linea(tipo="RESUMEN"))
            t = self.almacen.leer("s1")
            self.assertEqual(numeros(t), [1, 3])
            self.assertEqual(t["advertencias"], [{"linea": 2, "motivo": "línea demasiado larga"}])
            with archivo.open("ab") as f:
                f.write(gigante[:-1])
            t2 = self.almacen.leer("s1", t["cursor"])
            self.assertEqual((numeros(t2), t2["bytes_parciales"]), ([], len(gigante) - 1))

    def test_no_modifica_los_diarios(self):
        self.sesion("s1", (ESCENARIOS / "piloto-completo.jsonl").read_bytes())
        self.sesion("s2", linea(tipo="COMIENZO") + b'{"parcial')
        antes = huella_arbol(self.raiz)
        cursor = None
        for _ in range(3):
            self.almacen.listar()
            cursor = self.almacen.leer("s1", cursor)["cursor"]
            self.almacen.leer("s2")
        self.assertEqual(huella_arbol(self.raiz), antes)


class Rutas(Carpeta):
    def test_solo_diarios_conocidos(self):
        self.sesion("20261224T124632-055624Z", linea(tipo="COMIENZO"))
        (self.raiz / "replay.jsonl").write_bytes(linea(tipo="CONFIG"))
        (self.raiz / "notas.txt").write_text("no es un diario")
        (self.raiz / "vacia").mkdir()
        secreto = self.raiz.parent / "secreto.jsonl"
        secreto.write_bytes(linea(clave="fp_test_nunca"))
        self.assertEqual(sorted(self.almacen.descubrir()), ["20261224T124632-055624Z", "replay.jsonl"])
        for malo in ("..", "../secreto.jsonl", "..\\secreto.jsonl", str(secreto), "vacia", "notas.txt",
                     "20261224T124632-055624Z/diario.jsonl", "", "a" * 200, "con espacio", None, 7):
            with self.subTest(malo=malo):
                self.assertRaises(SesionDesconocida, self.almacen.leer, malo)

    def test_no_sigue_enlaces(self):
        fuera = self.raiz.parent / "fuera"
        fuera.mkdir()
        (fuera / "diario.jsonl").write_bytes(linea(clave="fp_test_nunca"))
        try:
            os.symlink(fuera / "diario.jsonl", self.raiz / "enlace.jsonl")
            os.symlink(fuera, self.raiz / "carpeta-enlace", target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Este usuario de Windows no puede crear enlaces simbólicos")
        self.assertEqual(self.almacen.descubrir(), {})
        self.assertRaises(SesionDesconocida, self.almacen.leer, "enlace.jsonl")
        self.assertRaises(SesionDesconocida, self.almacen.leer, "carpeta-enlace")

    def test_no_sigue_uniones_ni_enlaces_duros(self):
        fuera = self.raiz.parent / "fuera"
        fuera.mkdir()
        (fuera / "diario.jsonl").write_bytes(linea(clave="fp_test_nunca"))
        try:
            os.link(fuera / "diario.jsonl", self.raiz / "duro.jsonl")
        except (OSError, NotImplementedError):
            self.skipTest("No se pudo crear un enlace duro en la carpeta temporal")
        if os.name == "nt":
            import subprocess
            subprocess.run(["cmd", "/c", "mklink", "/J", str(self.raiz / "union"), str(fuera)],
                           capture_output=True, check=False)
        self.assertEqual(self.almacen.descubrir(), {})

    def test_carpeta_ausente(self):
        vacio = Almacen(self.raiz / "no-existe")
        self.assertEqual((vacio.descubrir(), vacio.listar()), ({}, []))


class Fichas(Carpeta):
    def test_listado_separa_estado_final_de_actividad(self):
        self.sesion("20261224T124632-055624Z", (ESCENARIOS / "caso-real.jsonl").read_bytes())
        self.sesion("20261224T124846-973770Z", (ESCENARIOS / "piloto-interrumpido.jsonl").read_bytes())
        (self.raiz / "replay.jsonl").write_bytes((ESCENARIOS / "replay-niveles.jsonl").read_bytes())
        fichas = {s["id"]: s for s in self.almacen.listar()}
        real = fichas["20261224T124632-055624Z"]
        self.assertEqual(real["creada_utc"], "2026-12-24T12:46:32Z")
        self.assertEqual(real["comienzo"]["modelo"], "auto")
        self.assertEqual(real["comienzo"]["consultas_maximas"], 1)
        self.assertIsNone(real["comienzo"]["modo"])                  # sesión 0.3 sin escáner
        self.assertEqual(real["resumen"]["estado"], "IA_VERIFICADA")
        self.assertEqual((real["decisiones"], real["lineas"], real["agentes"]), (1, 3, []))
        cortada = fichas["20261224T124846-973770Z"]
        self.assertIsNone(cortada["resumen"])
        self.assertEqual(cortada["interrumpido"], {"clase": "KeyboardInterrupt", "consultas_iniciadas": 2})
        replay = fichas["replay.jsonl"]
        self.assertEqual((replay["forma"], replay["modo"], replay["primer_tipo"]),
                         ("archivo", "DEMO FICTICIA", "CONFIG"))
        self.assertEqual(replay["resumen"]["estado"], "COBRO_SIMULADO")

    def test_sesion_con_escaner_se_identifica_y_las_anteriores_siguen_igual(self):
        self.sesion("con-escaner", (ESCENARIOS / "escaner-piloto.jsonl").read_bytes())
        self.sesion("manual", (ESCENARIOS / "piloto-completo.jsonl").read_bytes())
        fichas = {s["id"]: s for s in self.almacen.listar()}
        nueva, vieja = fichas["con-escaner"], fichas["manual"]
        self.assertEqual((nueva["comienzo"]["modo"], vieja["comienzo"]["modo"]), ("escaner", None))
        self.assertEqual((nueva["decisiones"], nueva["resumen"]["estado"], nueva["advertencias"]), (6, "FIN_DE_PRUEBA", 0))
        self.assertEqual(len(nueva["comienzo"]["mercados"]), 9)
        t = self.almacen.leer("con-escaner")
        tipos = {e["tipo"] for _, _, e in t["eventos"]}
        self.assertTrue({"ESCANER", "RANKING", "CONSULTA", "COBERTURA"} <= tipos)
        json.loads(cuerpo_json(t))

    def test_ficha_cuenta_entradas_salidas_y_modo_de_ejecucion(self):
        datos = (ESCENARIOS / "escaner-piloto.jsonl").read_bytes()
        self.sesion("simulada", datos)
        self.sesion("externa", linea(tipo="EJ_SESION", modo="SANDBOX") + linea(tipo="EJ_ESTADO", modo="SANDBOX"))
        fichas = {s["id"]: s for s in self.almacen.listar()}
        tipos = [json.loads(x)["tipo"] for x in datos.splitlines() if x]
        simulada = fichas["simulada"]
        self.assertGreater(tipos.count("ENTRADA"), 0)
        self.assertEqual((simulada["entradas"], simulada["salidas"], simulada["ejecucion"]),
                         (tipos.count("ENTRADA"), tipos.count("SALIDA"), None))
        self.assertEqual((fichas["externa"]["ejecucion"], fichas["externa"]["entradas"]), ("SANDBOX", 0))

    def test_agentes_solo_si_son_explicitos(self):
        self.sesion("s1", linea(tipo="DECISION", agente="alfa") + linea(tipo="DECISION", agente_id=2)
                    + linea(tipo="DECISION", modelo="auto"))
        self.assertEqual(self.almacen.listar()[0]["agentes"], ["2", "alfa"])

    def test_ficha_se_actualiza_al_crecer_el_diario(self):
        archivo = self.sesion("s1", linea(tipo="COMIENZO", utc="2026-01-01T00:00:00Z"))
        self.assertIsNone(self.almacen.listar()[0]["resumen"])
        with archivo.open("ab") as f:
            f.write(linea(tipo="RESUMEN", estado="FIN_DE_PRUEBA"))
        self.assertEqual(self.almacen.listar()[0]["resumen"]["estado"], "FIN_DE_PRUEBA")


class Proyecto(unittest.TestCase):
    def test_reglas_salen_del_motor(self):
        r = leer_reglas(RAIZ)
        self.assertEqual((r["inicio"], r["piso"], r["ventana"]), ("5000", "4750", 30))
        self.assertEqual(r["objetivos"][:4], ["250", "400", "500", "750"])
        self.assertEqual(r["premios"][3], "1350")
        self.assertIsNone(leer_reglas(PANEL))

    def test_escenarios_coinciden_con_el_motor_actual(self):
        """Si cambia el contrato de eventos del motor, hay que regenerar los escenarios."""
        sys.path.insert(0, str(RAIZ))
        sys.path.insert(0, str(PANEL / "herramientas"))
        try:
            import generar_escenarios
            for nombre, eventos in generar_escenarios.escenarios().items():
                with self.subTest(escenario=nombre):
                    guardado = (ESCENARIOS / f"{nombre}.jsonl").read_text(encoding="utf-8")
                    self.assertEqual(generar_escenarios.texto(eventos), guardado)
        finally:
            sys.path.remove(str(RAIZ))
            sys.path.remove(str(PANEL / "herramientas"))

    def test_el_servidor_no_abre_archivos_para_escribir(self):
        for archivo in (PANEL / "servidor").glob("*.py"):
            codigo = archivo.read_text(encoding="utf-8")
            for prohibido in ('"w"', '"a"', '"ab"', '"wb"', '"x"', "write_text", "write_bytes",
                              "unlink(", "os.remove", "subprocess", "requests", "urlopen"):
                with self.subTest(archivo=archivo.name, prohibido=prohibido):
                    self.assertNotIn(prohibido, codigo)


if __name__ == "__main__":
    unittest.main()
