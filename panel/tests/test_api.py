"""La API real, en un puerto local efímero, sobre carpetas temporales."""
import http.client
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest

import uvicorn

from servidor.app import crear_app

PANEL = Path(__file__).resolve().parent.parent
ESCENARIOS = PANEL / "web" / "src" / "pruebas" / "escenarios"


def linea(**campos):
    return (json.dumps(campos, ensure_ascii=False) + "\n").encode("utf-8")


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.resultados = base / "resultados"
        cls.resultados.mkdir()
        demo = base / "demo"
        (demo / "demo-uno").mkdir(parents=True)
        (demo / "demo-uno" / "diario.jsonl").write_bytes(linea(tipo="CONFIG", modo="DEMO"))
        web = base / "web"
        (web / "assets").mkdir(parents=True)
        (web / "index.html").write_text("<!doctype html><title>AscentLab</title>", encoding="utf-8")
        (web / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
        (base / "secreto.jsonl").write_bytes(linea(clave="fp_test_nunca"))
        app = crear_app(resultados=cls.resultados, demo=demo, web=web)
        cls.servidor = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
        cls.hilo = threading.Thread(target=cls.servidor.run, daemon=True)
        cls.hilo.start()
        limite = time.time() + 10
        while not cls.servidor.started and time.time() < limite:
            time.sleep(0.02)
        cls.puerto = cls.servidor.servers[0].sockets[0].getsockname()[1]

    @classmethod
    def tearDownClass(cls):
        cls.servidor.should_exit = True
        cls.hilo.join(timeout=10)
        cls.tmp.cleanup()

    def pedir(self, ruta, metodo="GET", cabeceras=None):
        c = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=10)
        try:
            c.request(metodo, ruta, headers=cabeceras or {})
            r = c.getresponse()
            return r.status, dict(r.getheaders()), r.read()
        finally:
            c.close()

    def json(self, ruta):
        estado, _, cuerpo = self.pedir(ruta)
        self.assertEqual(estado, 200, cuerpo)
        return json.loads(cuerpo)

    def sesion(self, nombre, contenido):
        carpeta = self.resultados / nombre
        carpeta.mkdir(exist_ok=True)
        (carpeta / "diario.jsonl").write_bytes(contenido)
        return carpeta / "diario.jsonl"

    def test_salud_y_reglas(self):
        s = self.json("/api/salud")
        self.assertEqual((s["app"], s["solo_lectura"]), ("ascentlab-panel", True))
        r = self.json("/api/reglas")["reglas"]
        self.assertEqual((r["inicio"], r["piso"], r["premios"][3]), ("5000", "4750", "1350"))

    def test_caso_real_por_http(self):
        self.sesion("20261224T124632-055624Z", (ESCENARIOS / "caso-real.jsonl").read_bytes())
        lista = self.json("/api/sesiones")
        ficha = next(s for s in lista["sesiones"] if s["id"] == "20261224T124632-055624Z")
        self.assertEqual(ficha["resumen"]["estado"], "IA_VERIFICADA")
        self.assertEqual(ficha["comienzo"]["mercados"], ["NAS100", "BTCUSDT", "ETHUSDT"])
        t = self.json("/api/sesiones/20261224T124632-055624Z/eventos")
        self.assertEqual([e["linea"] for e in t["eventos"]], [1, 2, 3])
        d = t["eventos"][1]["evento"]
        self.assertEqual((d["decision"]["stop_pb"], d["decision"]["objetivo_pb"]), (9, 20))
        self.assertEqual(t["eventos"][2]["evento"]["menor_distancia_al_piso_usd"], "250.00")
        self.assertNotIn("ENTRADA", [e["evento"]["tipo"] for e in t["eventos"]])

    def test_sondeo_incremental_con_escritura_parcial(self):
        archivo = self.sesion("progresiva", linea(tipo="COMIENZO"))
        vistos, cursor = [], ""
        nueva = linea(tipo="DECISION", decision={"accion": "ESPERAR"})
        pasos = [nueva[:15], nueva[15:], b"", linea(tipo="MARCAS") + linea(tipo="RESUMEN")[:9],
                 linea(tipo="RESUMEN")[9:]]
        for trozo in [b""] + pasos:
            with archivo.open("ab") as f:
                f.write(trozo)
            for _ in range(2):      # el segundo pedido simula una reconexión inmediata
                t = self.json(f"/api/sesiones/progresiva/eventos?cursor={cursor}")
                self.assertFalse(t["reinicio"])
                vistos += [(e["linea"], e["evento"]["tipo"]) for e in t["eventos"]]
                cursor = t["cursor"]
        self.assertEqual(vistos, [(1, "COMIENZO"), (2, "DECISION"), (3, "MARCAS"), (4, "RESUMEN")])

    def test_dos_sesiones_no_se_mezclan(self):
        self.sesion("uno", linea(tipo="COMIENZO", modelo="a") + linea(tipo="DECISION", de="uno"))
        self.sesion("dos", linea(tipo="COMIENZO", modelo="b"))
        uno = self.json("/api/sesiones/uno/eventos")
        dos = self.json("/api/sesiones/dos/eventos")
        self.assertEqual((uno["sesion"], len(uno["eventos"])), ("uno", 2))
        self.assertEqual((dos["sesion"], len(dos["eventos"])), ("dos", 1))
        cruzado = self.json(f"/api/sesiones/dos/eventos?cursor={uno['cursor']}")
        self.assertTrue(cruzado["reinicio"])
        self.assertEqual(cruzado["eventos"][0]["evento"]["modelo"], "b")

    def test_demo_separada_y_explicita(self):
        self.sesion("real-uno", linea(tipo="COMIENZO"))
        reales = [s["id"] for s in self.json("/api/sesiones")["sesiones"]]
        demos = self.json("/api/sesiones?origen=demo")
        self.assertNotIn("demo-uno", reales)
        self.assertEqual([(s["id"], s["origen"]) for s in demos["sesiones"]], [("demo-uno", "demo")])
        self.assertEqual(self.pedir("/api/sesiones/demo-uno/eventos")[0], 404)
        self.assertEqual(self.json("/api/sesiones/demo-uno/eventos?origen=demo")["origen"], "demo")
        self.assertEqual(self.pedir("/api/sesiones?origen=otro")[0], 422)

    def test_rutas_arbitrarias_rechazadas(self):
        for ruta in ("/api/sesiones/..%2Fsecreto.jsonl/eventos", "/api/sesiones/%2e%2e/eventos",
                     "/api/sesiones/..%5Csecreto.jsonl/eventos", "/api/sesiones/no-existe/eventos",
                     "/api/sesiones/C:%5CWindows%5Cwin.ini/eventos", "/api/otra-cosa",
                     "/assets/..%2F..%2Fsecreto.jsonl", "/secreto.jsonl", "/../secreto.jsonl"):
            with self.subTest(ruta=ruta):
                estado, _, cuerpo = self.pedir(ruta)
                self.assertIn(estado, (400, 404))
                self.assertNotIn(b"fp_test_nunca", cuerpo)

    def test_solo_lectura_y_anfitrion_local(self):
        for metodo in ("POST", "PUT", "DELETE", "PATCH"):
            self.assertEqual(self.pedir("/api/sesiones", metodo)[0], 405)
        self.assertEqual(self.pedir("/api/salud", cabeceras={"Host": "ejemplo.invalid"})[0], 400)
        estado, cabeceras, _ = self.pedir("/api/salud")
        self.assertEqual(estado, 200)
        self.assertNotIn("access-control-allow-origin", {k.lower() for k in cabeceras})
        self.assertEqual(self.pedir("/docs")[0], 404)
        self.assertEqual(self.pedir("/openapi.json")[0], 404)

    def test_frontend_del_mismo_origen_sin_recursos_remotos(self):
        estado, cabeceras, cuerpo = self.pedir("/")
        self.assertEqual(estado, 200)
        self.assertIn(b"AscentLab", cuerpo)
        csp = {k.lower(): v for k, v in cabeceras.items()}["content-security-policy"]
        self.assertIn("default-src 'self'", csp)
        self.assertIn("connect-src 'self'", csp)
        self.assertNotIn("http", csp)
        self.assertEqual(self.pedir("/assets/app.js")[0], 200)


if __name__ == "__main__":
    unittest.main()
