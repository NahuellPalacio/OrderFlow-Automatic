"""Piloto con escáner sobre reloj y proveedor simulados. Sin red, credenciales ni consumo del plan."""
from contextlib import redirect_stdout
from decimal import Decimal as D
from io import StringIO
import json
from pathlib import Path
import tempfile
import threading
import unittest

import agente
import instrumentos
from motor import leer_fecha
import piloto
import piloto_escaner
from simulacion import Fin, Guion, LENTA, Montaje

p = agente.propuesta
ESPERA = p(motivo="Dato ficticio: sin señal suficiente.")
TODOS_FINOS = {s: {"libro_fino": True} for s in ("NAS100", "SP500", "BTC", "ETH", "SOL", "XRP", "BNB", "SIM001")}


def elegir(simbolo=None, accion="LONG", stop=30, objetivo=60):
    """Modelo falso: entra en `simbolo` si está en la lista, o en el primero de la lista."""
    def respuesta(ctx):
        lista = list(ctx["mercados"])
        return p(accion, simbolo if simbolo in lista else lista[0], stop, objetivo, "Dato ficticio de prueba.")
    return respuesta


class Caso(unittest.TestCase):
    def tearDown(self):
        instrumentos.REGISTRO.clear()

    def correr(self, pasos, ciclos=6, hasta=None, **montaje):
        """`hasta` corta la corrida cuando ya se vio lo necesario: las pruebas quedan rápidas."""
        mo = Montaje(**montaje)
        modelo = Guion(pasos, mo.reloj, maximo=ciclos)
        resumen = mo.correr(modelo, ciclos, hasta=hasta)
        return mo, modelo, resumen


def tras(tipo, n, minutos=0):
    """Corta después del n-ésimo evento `tipo` y de `minutos` cortes más."""
    def listo(eventos):
        vistos = [i for i, e in enumerate(eventos) if e["tipo"] == tipo]
        return len(vistos) >= n and sum(e["tipo"] == "RANKING" for e in eventos[vistos[n - 1]:]) >= minutos
    return listo


class Ciclo(Caso):
    @LENTA
    def test_una_consulta_conjunta_cada_quince_minutos(self):
        mo, modelo, r = self.correr([(elegir(), 20), (ESPERA, 20)])
        consultas, decisiones, rankings = mo.de("CONSULTA"), mo.de("DECISION"), mo.de("RANKING")
        self.assertEqual((len(consultas), modelo.usadas, r["consultas"], r["estado"]), (6, 6, 6, "FIN_DE_PRUEBA"))
        self.assertEqual(len(rankings), 91)
        cortes = [leer_fecha(x["corte"]) for x in rankings]
        self.assertTrue(all(b - a == 60 for a, b in zip(cortes, cortes[1:])))
        self.assertEqual([leer_fecha(c["corte"]) - cortes[0] for c in consultas], [900 * i for i in range(6)])
        for ctx in modelo.contextos:
            self.assertLessEqual(len(ctx["mercados"]), 5)
            self.assertTrue(all(len(v) == 30 for v in ctx["mercados"].values()))
            self.assertEqual(ctx["escaner"]["formula"], "escaner-2")
            # El movimiento es por minuto y tiene que decirlo: sin la unidad se compara con el costo de la operación.
            self.assertIn("movimiento_por_minuto_pb es la mediana", ctx["escaner"]["nota"])
            self.assertTrue(all("movimiento_por_minuto_pb" in c for c in ctx["escaner"]["candidatos"]))
        primera = consultas[0]
        del_corte = next(x for x in rankings if x["corte"] == primera["corte"])
        self.assertEqual([e["simbolo"] for e in primera["enviados"]], del_corte["top"])
        self.assertEqual(len(primera["enviados"]), 5)
        self.assertEqual(list(modelo.contextos[0]["mercados"]), del_corte["top"])
        self.assertEqual(decisiones[0]["enviados"], del_corte["top"])
        self.assertEqual([d["consulta"] for d in decisiones], [1, 2, 3, 4, 5, 6])

    @LENTA
    def test_la_entrada_se_aplica_en_el_minuto_siguiente_con_las_protecciones_del_motor(self):
        mo, modelo, _ = self.correr([(elegir(), 20), (ESPERA, 20)], hasta=tras("DECISION", 2))
        d = mo.de("DECISION")[0]
        entradas = mo.de("ENTRADA")
        self.assertEqual(len(entradas), 1)
        e = entradas[0]
        self.assertEqual(leer_fecha(e["utc"]), leer_fecha(d["utc"]) + 60)
        self.assertEqual((e["mercado"], e["lado"], e["consulta"], e["operacion"]), (d["decision"]["mercado"], "LONG", 1, 1))
        self.assertIn(e["mercado"], d["enviados"])
        self.assertLessEqual(D(e["riesgo_estimado"]), 10)
        self.assertLessEqual(D(e["cantidad"]) * D(e["precio"]), 2500)
        # Con posición abierta la consulta solo lleva su instrumento y no admite otra entrada.
        con_posicion = [c for c in mo.de("CONSULTA") if c["con_posicion"]]
        self.assertTrue(con_posicion)
        for c in con_posicion:
            self.assertEqual([x["simbolo"] for x in c["enviados"]], [e["mercado"]])
        ctx = modelo.contextos[1]
        self.assertEqual(list(ctx["mercados"]), [e["mercado"]])
        self.assertIsNotNone(ctx["cuenta"]["posicion"])
        otro = next(s for s in d["enviados"] if s != e["mercado"])
        self.assertRaises(ValueError, agente.validar, p("LONG", otro, 30, 60, "otra"), ctx)
        self.assertRaises(ValueError, agente.validar, p("SHORT", e["mercado"], 30, 60, "otra"), ctx)

    @LENTA
    def test_el_conjunto_exacto_se_conserva_aunque_el_ranking_cambie(self):
        mo, modelo, _ = self.correr([(ESPERA, 20)], hasta=tras("DECISION", 4))
        consultas = mo.de("CONSULTA")
        listas = [[e["simbolo"] for e in c["enviados"]] for c in consultas]
        self.assertGreater(len({tuple(x) for x in listas}), 1)          # el ranking cambió entre consultas
        for c, d, ctx in zip(consultas, mo.de("DECISION"), modelo.contextos):
            self.assertEqual(d["enviados"], [e["simbolo"] for e in c["enviados"]])
            self.assertEqual(list(ctx["mercados"]), d["enviados"])
            self.assertEqual(d["contexto_sha256"], c["contexto_sha256"])
            self.assertEqual(d["contexto_sha256"], agente.huella(ctx))
            self.assertEqual([x["puesto"] for x in c["enviados"]], [1, 2, 3, 4, 5])

    @LENTA
    def test_misma_entrada_misma_corrida(self):
        uno, _, _ = self.correr([(elegir(), 20), (ESPERA, 31)], hasta=tras("DECISION", 2))
        instrumentos.REGISTRO.clear()
        dos, _, _ = self.correr([(elegir(), 20), (ESPERA, 31)], hasta=tras("DECISION", 2))
        self.assertEqual(json.dumps(uno.eventos), json.dumps(dos.eventos))

    def test_tiempos_separados_y_medidos_con_reloj_monotonico(self):
        mo, _, _ = self.correr([(ESPERA, 34)], hasta=tras("DECISION", 1))
        d, c, r = mo.de("DECISION")[0], mo.de("CONSULTA")[0], mo.de("RANKING")[0]
        t = d["tiempos"]
        self.assertEqual((t["cierre"], t["datos_s"], t["codex_s"], t["plazo_s"]), (d["utc"], 2.0, 34.0, 59))
        self.assertEqual(t["codex_fin_s"], t["codex_inicio_s"] + t["codex_s"])
        self.assertEqual((r["datos_s"], c["inicio_s"]), (2.0, t["codex_inicio_s"]))
        # recibida - utc incluye la espera previa: no mide por sí sola la inferencia.
        self.assertEqual(leer_fecha(d["recibida"]) - leer_fecha(d["utc"]), 36)
        self.assertEqual(mo.de("ESCANER")[0]["columnas"][:5], ["simbolo", "estado", "motivo", "etapa", "puesto"])


class Elegibles(Caso):
    @LENTA
    def test_cero_elegibles_registra_abstencion_y_no_consulta(self):
        mo, modelo, _ = self.correr([(elegir(), 20)], fallas=TODOS_FINOS, hasta=tras("ABSTENCION", 3, 2))
        self.assertEqual((modelo.usadas, len(mo.de("CONSULTA")), len(mo.de("ENTRADA"))), (0, 0, 0))
        abstenciones = mo.de("ABSTENCION")
        self.assertEqual(len(abstenciones), 3)
        self.assertIn("sin candidatos", abstenciones[0]["motivo"])
        cortes = [leer_fecha(a["corte"]) for a in abstenciones]
        self.assertEqual([b - a for a, b in zip(cortes, cortes[1:])], [900, 900])
        fila = mo.de("RANKING")[0]["filas"][0]
        self.assertEqual((fila[1], fila[2]), ("profundidad_insuficiente", "sin profundidad para el nocional de referencia"))

    def test_verificacion_sin_candidatos_termina_sin_gastar_la_consulta(self):
        mo, modelo, r = self.correr([(elegir(), 20)], ciclos=1, fallas=TODOS_FINOS)
        self.assertEqual((r["estado"], modelo.usadas, len(mo.de("DECISION"))), ("ESCANER_SIN_CANDIDATOS", 0, 0))

    @LENTA
    def test_uno_tres_cinco_y_ocho_elegibles_sin_relleno(self):
        orden = ["NAS100", "SP500", "BTC", "ETH", "SOL", "XRP", "BNB", "SIM001"]
        for n in (1, 3, 5, 8):
            with self.subTest(elegibles=n):
                fallas = {s: {"libro_fino": True} for s in orden[n:]}
                mo, modelo, _ = self.correr([(ESPERA, 20)], ciclos=1, fallas=fallas)
                enviados = [e["simbolo"] for e in mo.de("CONSULTA")[0]["enviados"]]
                self.assertEqual(len(enviados), min(n, 5))
                self.assertEqual(len(set(enviados)), len(enviados))
                self.assertTrue(set(enviados) <= set(orden[:n]))
                self.assertEqual(list(modelo.contextos[0]["mercados"]), enviados)
                self.assertEqual(mo.de("RANKING")[0]["aptos"], n)
                instrumentos.REGISTRO.clear()


class Propuestas(Caso):
    def test_fuera_de_la_lista_cero_entradas(self):
        fuera = lambda ctx: p("LONG", "DOGE", 30, 60, "Dato ficticio fuera de la lista.")
        mo = Montaje(8)
        modelo = Guion([(fuera, 20)], mo.reloj, maximo=6)
        self.assertRaises(ValueError, mo.correr, modelo, 6)
        self.assertEqual((len(mo.de("ENTRADA")), len(mo.de("DECISION")), modelo.usadas), (0, 0, 1))
        invalida = mo.de("DECISION_INVALIDA")[0]
        self.assertEqual((invalida["consulta"], invalida["motivo"]), (1, "Entrada no admisible"))
        # Un mercado apto pero fuera de los cinco enviados también se rechaza.
        instrumentos.REGISTRO.clear()
        mo = Montaje(8)
        sexto = lambda ctx: p("LONG", next(s for s in ("NAS100", "SP500", "BTC", "ETH", "SOL", "XRP")
                                           if s not in ctx["mercados"]), 30, 60, "Fuera de los cinco.")
        self.assertRaises(ValueError, mo.correr, Guion([(sexto, 20)], mo.reloj, maximo=6), 6)
        self.assertEqual(len(mo.de("ENTRADA")), 0)

    @LENTA
    def test_tardia_se_descarta_y_no_abre(self):
        mo, _, _ = self.correr([(elegir(), 58)], hasta=tras("DESCARTADA", 2, 4))
        self.assertEqual((len(mo.de("DESCARTADA")), len(mo.de("ENTRADA"))), (2, 0))
        self.assertEqual({d["motivo"] for d in mo.de("DESCARTADA")}, {"Respuesta fuera de plazo"})
        self.assertEqual([d["consulta"] for d in mo.de("DESCARTADA")], [1, 2])
        self.assertEqual(mo.de("DECISION")[0]["tiempos"]["codex_fin_s"], 60.0)

    def test_ocho_mercados_y_respuesta_de_34_segundos_llega_a_tiempo(self):
        mo, _, _ = self.correr([(elegir(), 34), (ESPERA, 34)], hasta=tras("DECISION", 1, 4))
        self.assertEqual((len(mo.de("DESCARTADA")), len(mo.de("ENTRADA"))), (0, 1))
        self.assertEqual(mo.de("DECISION")[0]["tiempos"]["codex_fin_s"], 36.0)

    def test_solo_lectura_nunca_abre(self):
        mo, modelo, r = self.correr([(elegir(), 20)], ciclos=1)
        d = mo.de("DECISION")[0]
        self.assertTrue(d["solo_lectura"])
        self.assertEqual((r["estado"], r["consultas"], r["posicion_abierta"], r["operaciones_cerradas"]), ("IA_VERIFICADA", 1, False, 0))
        self.assertEqual((len(mo.de("ENTRADA")), len(mo.de("MARCAS")), len(mo.de("RANKING"))), (0, 0, 1))
        self.assertEqual(d["decision"]["accion"], "LONG")

    def test_cotas_de_consultas_del_menu(self):
        mo = Montaje(8)
        self.assertRaises(ValueError, mo.correr, Guion([(ESPERA, 1)], mo.reloj, maximo=6), 3)
        self.assertRaises(ValueError, mo.correr, Guion([(ESPERA, 1)], mo.reloj, maximo=96), 6)
        self.assertEqual(mo.eventos, [])

    def test_veto_si_el_mercado_deja_de_ser_apto_antes_de_aplicar(self):
        # BTC se queda sin marcas justo después de la consulta del primer corte.
        mo, _, _ = self.correr([(elegir("BTC"), 20), (ESPERA, 20)], n=5, hasta=tras("DECISION", 1, 5),
                               fallas={"BTC": {"cerrado": [(125, 10 ** 6)]}})
        d = mo.de("DECISION")[0]
        self.assertEqual(d["decision"]["mercado"], "BTC")
        vetos = mo.de("VETO")
        self.assertEqual(len(vetos), 1)
        v = vetos[0]
        self.assertEqual((v["origen"], v["mercado"], v["consulta"]), ("escaner", "BTC", 1))
        self.assertEqual(leer_fecha(v["utc"]), leer_fecha(d["utc"]) + 60)
        self.assertIn("dejó de ser apto antes de aplicar", v["motivo"])
        self.assertEqual(len(mo.de("ENTRADA")), 0)                    # no se cambia el mercado de la propuesta
        ultima = {f[0]: f for f in mo.de("RANKING")[-1]["filas"]}
        self.assertEqual(ultima["BTC"][1], "sin_marcas_recientes")
        self.assertEqual(mo.de("RANKING")[-1]["aptos"], 4)            # los demás continúan


class Posicion(Caso):
    @LENTA
    def test_posicion_en_nas100_que_cae_al_puesto_doce(self):
        otros = ["BTC", "ETH", "SOL", "XRP", "BNB"] + [f"SIM{i:03d}" for i in range(1, 8)]
        fallas = {s: {"cerrado": [(0, 300)]} for s in otros[:9]}
        fallas["NAS100"] = {"volatilidad_pb": 1.2, "spread_pb": 9, "profundidad": 4000, "saltos": {52: -90}}
        mo, modelo, _ = self.correr([(elegir("NAS100", stop=40, objetivo=400), 20), (ESPERA, 20)], n=14,
                                    fallas=fallas, hasta=tras("SALIDA", 1, 1))
        entrada = mo.de("ENTRADA")
        self.assertEqual([(e["mercado"], e["lado"]) for e in entrada], [("NAS100", "LONG")])
        # Sigue vigilado aunque caiga en el ranking, y se muestra aparte.
        puestos = [(x["corte"], next(f[4] for f in x["filas"] if f[0] == "NAS100")) for x in mo.de("RANKING")
                   if x["posicion"] == "NAS100"]
        self.assertGreaterEqual(max(n for _, n in puestos if n), 12)
        self.assertEqual(len(mo.de("CONSULTA")), 4)
        for c in mo.de("CONSULTA")[1:]:
            self.assertEqual(([e["simbolo"] for e in c["enviados"]], c["con_posicion"]), (["NAS100"], True))
        ultima = mo.de("CONSULTA")[3]                                 # ya con los catorce mercados aptos
        self.assertNotIn("NAS100", ultima["top"])
        self.assertGreaterEqual(ultima["enviados"][0]["puesto"], 12)
        # La protección del motor actúa en su minuto, sin esperar al modelo.
        salida = mo.de("SALIDA")[0]
        self.assertEqual((salida["mercado"], salida["motivo"], salida["operacion"]), ("NAS100", "STOP", 1))
        self.assertNotIn("consulta", salida)
        self.assertEqual((leer_fecha(salida["utc"]) - leer_fecha(mo.de("COMIENZO")[0]["utc"])) % 900 != 0, True)
        self.assertEqual(len(mo.de("ENTRADA")), 1)                    # una sola posición global

    @LENTA
    def test_posicion_en_un_mercado_que_se_queda_quieto_se_sigue_consultando_y_se_cierra(self):
        cerrar = p("CERRAR", "", 0, 0, "Dato ficticio de prueba.")
        mo, _, _ = self.correr([(elegir("BTC", stop=300, objetivo=600), 20), (cerrar, 20)], n=5,
                               fallas={"BTC": {"quieto": 420}}, hasta=tras("SALIDA", 1))
        segunda = mo.de("CONSULTA")[1]
        # Ya no admite entradas, pero la posición se sigue vigilando y se puede cerrar.
        self.assertEqual((segunda["con_posicion"], [(e["simbolo"], e["estado"]) for e in segunda["enviados"]]),
                         (True, [("BTC", "sin_movimiento")]))
        self.assertNotIn("BTC", segunda["top"])
        self.assertEqual([(s["mercado"], s["motivo"]) for s in mo.de("SALIDA")], [("BTC", "MODELO")])
        self.assertEqual(mo.de("VETO"), [])

    def test_falta_el_precio_de_la_posicion_y_se_recupera_del_historico(self):
        mo, _, _ = self.correr([(elegir("BTC", stop=300, objetivo=600), 20), (ESPERA, 20)], n=5,
                               fallas={"BTC": {"huecos_reparables": [6]}}, hasta=tras("RECUPERACION", 1, 3))
        incidentes = mo.de("INCIDENTE")
        self.assertEqual([(i["clase"], i["mercado"]) for i in incidentes], [("sin_precio_de_posicion", "BTC")])
        recuperacion = mo.de("RECUPERACION")[0]
        self.assertEqual(recuperacion["utc"], incidentes[0]["utc"])
        minutos = [leer_fecha(x["utc"]) for x in mo.de("MARCAS")]
        self.assertEqual(len(minutos), len(set(minutos)))
        self.assertTrue(all(b - a == 60 for a, b in zip(minutos, minutos[1:])))
        con_btc = [x for x in mo.de("MARCAS") if x["utc"] == incidentes[0]["utc"]][0]
        t = leer_fecha(incidentes[0]["utc"])
        self.assertEqual(con_btc["precios"]["BTC"], [str(x) for x in mo.mercado.vela("BTC", t)])
        self.assertEqual((len(mo.de("ENTRADA")), len(mo.de("SALIDA"))), (1, 0))

    def test_sin_recuperacion_se_interrumpe_sin_inventar_una_salida(self):
        mo = Montaje(5, fallas={"BTC": {"cerrado": [(360, 10 ** 6)]}})
        modelo = Guion([(elegir("BTC", stop=300, objetivo=600), 20), (ESPERA, 20)], mo.reloj, maximo=6)
        with self.assertRaisesRegex(ValueError, "Falta el precio de la posición"):
            mo.correr(modelo, 6)
        self.assertEqual([i["clase"] for i in mo.de("INCIDENTE")], ["sin_precio_de_posicion", "sin_recuperacion"])
        self.assertEqual((len(mo.de("ENTRADA")), len(mo.de("SALIDA")), len(mo.de("RESUMEN"))), (1, 0, 0))
        ultimo_minuto = leer_fecha(mo.de("MARCAS")[-1]["utc"])
        self.assertLess(ultimo_minuto, leer_fecha(mo.de("INCIDENTE")[0]["utc"]))


class Conexion(Caso):
    @LENTA
    def test_reconexion_sin_consultas_ni_minutos_duplicados(self):
        mo, modelo, _ = self.correr([(ESPERA, 20)], caidas=[(400, 470)], hasta=tras("DECISION", 3))
        self.assertEqual((modelo.usadas, len(mo.de("CONSULTA")), mo.cliente.reconexiones), (3, 3, 1))
        minutos = [leer_fecha(x["utc"]) for x in mo.de("MARCAS")]
        self.assertEqual(len(minutos), 30)
        self.assertTrue(all(b - a == 60 for a, b in zip(minutos, minutos[1:])))
        cortes = [x["corte"] for x in mo.de("RANKING")]
        self.assertEqual(len(cortes), len(set(cortes)))
        aptos = [x["aptos"] for x in mo.de("RANKING")]
        self.assertEqual((min(aptos), aptos[-1]), (0, 8))
        durante = next(x for x in mo.de("RANKING") if x["aptos"] == 0)
        self.assertTrue(all(f[1] in ("sin_marcas_recientes", "hueco_en_velas", "sin_libro", "libro_vencido") for f in durante["filas"]))
        self.assertEqual(len(mo.de("ENTRADA")), 0)

    @LENTA
    def test_reconexion_con_posicion_abierta_repara_antes_de_seguir(self):
        mo, _, _ = self.correr([(elegir("BTC", stop=300, objetivo=600), 20), (ESPERA, 20)], n=5,
                               caidas=[(300, 320)], hasta=tras("DECISION", 2))
        incidentes = mo.de("INCIDENTE")
        # Se da por incompleto todo minuto que el corte pudo tocar, y cada uno se recupera.
        self.assertIn(len(incidentes), (1, 2))
        self.assertEqual({i["clase"] for i in incidentes}, {"sin_precio_de_posicion"})
        self.assertEqual([x["utc"] for x in mo.de("RECUPERACION")], [i["utc"] for i in incidentes])
        self.assertEqual((len(mo.de("ENTRADA")), mo.servidor.conexiones), (1, 2))
        minutos = [leer_fecha(x["utc"]) for x in mo.de("MARCAS")]
        self.assertTrue(all(b - a == 60 for a, b in zip(minutos, minutos[1:])))

    @LENTA
    def test_cuota_de_historico_agotada_reduce_la_cobertura_sin_detener(self):
        mo = Montaje(8)
        mo.servidor.cuota_historial = 2
        modelo = Guion([(ESPERA, 20)], mo.reloj, maximo=6)
        mo.correr(modelo, 6, hasta=tras("DECISION", 2))
        primero = mo.de("RANKING")[0]
        self.assertEqual(primero["aptos"], 2)
        self.assertEqual(len(mo.de("CONSULTA")[0]["enviados"]), 2)
        self.assertEqual(mo.de("COBERTURA")[0]["historial_pendiente"], 6)
        self.assertEqual((mo.de("RANKING")[-1]["aptos"], modelo.usadas), (8, 2))
        horas = mo.servidor.historiales
        self.assertTrue(all(sum(1 for x in horas if t <= x < t + 60) <= 2 for t in horas))

    @LENTA
    def test_catalogo_de_setenta_no_bloquea_el_motor(self):
        mo, _, r = self.correr([(ESPERA, 20)], ciclos=1, n=70)
        cobertura = mo.de("COBERTURA")[0]
        self.assertEqual((cobertura["publicados"], cobertura["etapa2"], cobertura["etapa1"]), (70, 60, 10))
        self.assertEqual(len(cobertura["liviana"]), 10)
        ranking = mo.de("RANKING")[0]
        self.assertEqual((ranking["evaluados"], ranking["aptos"], ranking["datos_s"]), (60, 60, 2.0))
        self.assertLessEqual(mo.servidor.max_libros, 60)
        self.assertEqual(mo.servidor.rechazos_cuota, 0)
        self.assertEqual(len(mo.de("CONSULTA")[0]["enviados"]), 5)
        self.assertEqual(r["escaner"]["etapa1"], 10)

    @LENTA
    def test_dos_sesiones_simultaneas_no_se_mezclan(self):
        with tempfile.TemporaryDirectory() as carpeta, redirect_stdout(StringIO()):
            sesiones = []

            def una(n, semilla):
                registro = piloto.Registro(carpeta)
                mo = Montaje(n, semilla=semilla)
                modelo = Guion([(elegir(), 20), (ESPERA, 20)], mo.reloj, maximo=6)
                vistas = []

                def anotar(evento):
                    registro(evento)
                    vistas.append(evento["tipo"])
                    if vistas.count("DECISION") == 2:
                        raise Fin
                try:
                    piloto_escaner.observar(mo.fuente, modelo, anotar, 6, mo.reloj.ahora, mo.reloj.ahora,
                                            sesion=registro.ruta.name, avisar=lambda *_: None)
                except Fin:
                    pass
                sesiones.append((registro.ruta, n, modelo))
            hilos = [threading.Thread(target=una, args=a) for a in ((5, 7), (9, 11))]
            for h in hilos:
                h.start()
            for h in hilos:
                h.join()
            self.assertEqual(len({ruta.name for ruta, _, _ in sesiones}), 2)
            for ruta, n, modelo in sesiones:
                eventos = [json.loads(x) for x in (Path(ruta) / "diario.jsonl").read_text(encoding="utf-8").splitlines()]
                propios = {e["sesion"] for e in eventos if "sesion" in e}
                self.assertEqual(propios, {ruta.name})
                simbolos = {f[0] for e in eventos if e["tipo"] == "RANKING" for f in e["filas"]}
                self.assertEqual(len(simbolos), n)
                self.assertEqual(sum(e["tipo"] == "CONSULTA" for e in eventos), 2)
                self.assertEqual(modelo.usadas, 2)
                self.assertLessEqual(sum(e["tipo"] == "ENTRADA" for e in eventos), 1)


if __name__ == "__main__":
    unittest.main()
