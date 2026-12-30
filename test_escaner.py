"""Catálogo y ranking del escáner. Sin red, sin credenciales y sin consultas al modelo."""
from decimal import Decimal as D
from fractions import Fraction
import io
import json
from pathlib import Path
import random
import tempfile
import unittest
import urllib.error

import catalogo
import escaner
from escaner import Ajustes, Libro, Observacion
import instrumentos
from motor import NOTIONAL_MAX, VENTANA
import simulacion

BASE = Path(__file__).parent
CORTE = 1798200000


def mercado(simbolo, categoria="crypto", proveedor="binance", **extra):
    crudo = dict(market_id=f"{proveedor}|{simbolo}USDT", provider=proveedor, symbol=simbolo,
                 coin=f"{simbolo}USDT", size_decimals=3, max_leverage=5, tick_size=0.01, size_step=0.001,
                 min_size=0.001, min_notional=10, default_venue=True, contract_size=1, category=categoria)
    crudo.update(extra)
    return crudo


def velas(n=30, precio=100, rango=0.05, corte=CORTE, saltar=()):
    """n velas consecutivas que terminan en el minuto anterior al corte."""
    lista = []
    for i in range(n):
        t = corte - 60 * (n - i)
        if t in saltar:
            continue
        p = D(str(precio))
        lista.append((t, p, p + D(str(rango)), p - D(str(rango)), p))
    return tuple(lista)


def libro(medio=100, spread_pb=2, fondo=50000, niveles=8, edad=1, corte=CORTE):
    medio = D(str(medio))
    bids, asks = [], []
    for i in range(niveles):
        paso = D(str(spread_pb)) / 20000 + D(i) * D("0.0002")
        bids.append((medio * (1 - paso), D(str(fondo)) / medio))
        asks.append((medio * (1 + paso), D(str(fondo)) / medio))
    return Libro(corte - edad, tuple(bids), tuple(asks))


def observacion(simbolo, rango=0.05, spread_pb=2, fondo=50000, categoria="crypto", etapa=2, **extra):
    m = catalogo.normalizar([mercado(simbolo, categoria)])[0][0]
    return Observacion(m, extra.get("velas", velas(rango=rango)), extra.get("libro", libro(spread_pb=spread_pb, fondo=fondo)), etapa)


class Percentiles(unittest.TestCase):
    def test_rango_medio_en_empates(self):
        self.assertEqual(escaner.percentiles([1, 1, 2]), [25, 25, 100])
        self.assertEqual(escaner.percentiles([4, 1, 3, 2]), [100, 0, Fraction(200, 3), Fraction(100, 3)])
        self.assertEqual(sum(escaner.percentiles([7, 7, 7, 9, 9, 1])) / 6, 50)

    def test_neutral_con_uno_o_con_todos_iguales(self):
        self.assertEqual(escaner.percentiles([5]), [50])
        self.assertEqual(escaner.percentiles([3, 3, 3]), [50, 50, 50])
        self.assertEqual(escaner.percentiles([]), [])


class Ranking(unittest.TestCase):
    def test_cero_uno_tres_cinco_y_ocho_elegibles(self):
        for n in (0, 1, 3, 5, 8):
            with self.subTest(elegibles=n):
                obs = [observacion(f"M{i}", rango=0.01 * (i + 1), fondo=20000 + 5000 * i) for i in range(n)]
                obs += [observacion("VIEJO", libro=libro(edad=90)), observacion("HUECO", velas=velas(saltar=(CORTE - 300,)))]
                r = escaner.clasificar(obs, CORTE, Ajustes())
                enviados = [f.simbolo for f in r.candidatos()]
                self.assertEqual(len(enviados), min(n, 5))
                self.assertEqual(len(set(enviados)), len(enviados))
                self.assertTrue(all(s.startswith("M") for s in enviados))
                self.assertEqual([f.puesto for f in r.aptos], list(range(1, n + 1)))
                if n == 1:
                    self.assertEqual(r.aptos[0].puntaje, 50)

    def test_un_mercado_casi_quieto_no_entra_a_la_lista(self):
        # Libro enorme y costo mínimo, pero 0,3 pb por minuto: como un índice con la bolsa cerrada.
        obs = [observacion("QUIETO", rango=0.0015, spread_pb=0.25, fondo=900000),
               observacion("A", rango=0.05), observacion("B", rango=0.08)]
        r = escaner.clasificar(obs, CORTE, Ajustes())
        self.assertEqual(sorted(f.simbolo for f in r.candidatos()), ["A", "B"])
        quieto = r.fila("QUIETO")
        self.assertEqual((quieto.estado, quieto.puesto), ("sin_movimiento", None))
        self.assertEqual(quieto.motivo, "poco movimiento: 0.30 pb por minuto, mínimo 1")
        self.assertIsNotNone(quieto.profundidad_usd)
        self.assertIsNotNone(quieto.costo_pb)
        desactivado = escaner.clasificar(obs, CORTE, Ajustes(movimiento_minimo_pb=D(0)))
        self.assertEqual(desactivado.aptos[0].simbolo, "QUIETO")
        self.assertRaises(ValueError, Ajustes, movimiento_minimo_pb=D(-1))

    def test_misma_informacion_en_distinto_orden(self):
        obs = [observacion(f"M{i}", rango=0.01 * (1 + i % 4), spread_pb=1 + i % 3, fondo=20000 + 7000 * (i % 5))
               for i in range(11)] + [observacion("SINLIBRO", libro=None)]
        base = escaner.clasificar(obs, CORTE, Ajustes())
        azar = random.Random(3)
        for _ in range(6):
            mezcla = obs[:]
            azar.shuffle(mezcla)
            otro = escaner.clasificar(mezcla, CORTE, Ajustes())
            self.assertEqual(otro.filas, base.filas)
            self.assertEqual(otro.datos(), base.datos())
            self.assertEqual([f.id for f in otro.candidatos()], [f.id for f in base.candidatos()])

    def test_empates_por_menor_costo_y_luego_identificador(self):
        r = escaner.clasificar([observacion("ZZ"), observacion("AA"), observacion("MM")], CORTE, Ajustes())
        self.assertEqual([f.puntaje for f in r.aptos], [50, 50, 50])
        self.assertEqual([f.simbolo for f in r.aptos], ["AA", "MM", "ZZ"])
        caro = observacion("AA", categoria="crypto")
        barato = observacion("ZZ", categoria="indices")
        r = escaner.clasificar([caro, barato], CORTE, Ajustes(peso_movimiento=50, peso_liquidez=50, peso_costo=0))
        self.assertEqual([f.puntaje for f in r.aptos], [50, 50])
        self.assertEqual([f.simbolo for f in r.aptos], ["ZZ", "AA"])

    def test_se_ordena_por_puntaje_sin_redondear(self):
        obs = [observacion(f"M{i:02d}", rango=0.01 + 0.0001 * i, fondo=30000 + i) for i in range(30)]
        r = escaner.clasificar(obs, CORTE, Ajustes())
        puntajes = [f.puntaje for f in r.aptos]
        self.assertEqual(puntajes, sorted(puntajes, reverse=True))
        self.assertTrue(all(isinstance(p, Fraction) for p in puntajes))
        self.assertGreater(len(set(puntajes)), 20)

    def test_componentes_y_pesos(self):
        movido = observacion("MOV", rango=0.30, fondo=20000, spread_pb=6)
        liquido = observacion("LIQ", rango=0.02, fondo=90000, spread_pb=1)
        r = escaner.clasificar([movido, liquido], CORTE, Ajustes())
        mov, liq = r.fila("MOV"), r.fila("LIQ")
        self.assertEqual((mov.p_mov, mov.p_liq, mov.p_costo), (100, 0, 100))
        self.assertEqual(mov.puntaje, 35)       # 35 de movimiento, 0 de liquidez, 0 de costo invertido
        self.assertEqual(liq.puntaje, 65)
        solo_mov = escaner.clasificar([movido, liquido], CORTE, Ajustes(peso_movimiento=100, peso_liquidez=0, peso_costo=0))
        self.assertEqual(solo_mov.aptos[0].simbolo, "MOV")

    def test_movimiento_es_la_mediana_del_rango_verdadero(self):
        serie = list(velas(rango=0.05))
        self.assertEqual(escaner.movimiento(serie, 15, D(500)), D("10"))        # 0,10 sobre 100
        t, o, h, l, c = serie[-3]
        serie[-3] = (t, o, o * 3, l, c)                                         # un valor extremo
        self.assertEqual(escaner.movimiento(serie, 15, D(500)), D("10"))
        salto = [(t, D(100), D(100), D(100), D(100)) for t, *_ in serie[:-1]] + [(serie[-1][0], D(110), D(110), D(110), D(110))]
        self.assertEqual(escaner.movimiento(salto, 15, D(500)), 0)
        todos = [(t, o, o * 2, l, c) for t, o, h, l, c in serie]
        self.assertEqual(escaner.movimiento(todos, 15, D(500)), D(500))         # recorte del valor extremo

    def test_costo_desglosado_sin_duplicar_el_spread(self):
        f = escaner.evaluar(observacion("BTC", spread_pb=4), CORTE, Ajustes())
        self.assertEqual(f.comision_pb, 6)                       # dos ejecuciones al 0,03 %
        self.assertEqual(f.cruce_pb, f.spread_pb)                # el cruce ya contiene el spread
        self.assertEqual(f.swap_pb, D("0.125"))                  # una hora de un swap diario de 3 pb
        self.assertEqual(f.costo_pb, f.comision_pb + f.cruce_pb + f.swap_pb)
        self.assertEqual(f.motor_pb, 6 + 2 * 2 + D("0.125"))     # lo que contabiliza el motor: fricción fija
        indice = escaner.evaluar(observacion("NAS", categoria="indices", spread_pb=4), CORTE, Ajustes())
        self.assertEqual((indice.comision_pb, indice.swap_pb), (D("0.5"), D("0.0625")))
        fino = escaner.evaluar(observacion("BTC", fondo=900, niveles=8, libro=libro(fondo=900)), CORTE, Ajustes())
        self.assertGreater(fino.cruce_pb, fino.spread_pb)        # varios niveles: aparece el deslizamiento

    def test_liquidez_es_el_lado_mas_debil_dentro_de_la_banda(self):
        l = libro(fondo=50000)
        l = Libro(l.t, l.bids, tuple((px, sz / 2) for px, sz in l.asks))
        f = escaner.evaluar(observacion("BTC", libro=l), CORTE, Ajustes(banda_pb=D(10)))
        dentro = [px * sz for px, sz in l.asks if px <= D("100.1")]
        self.assertEqual(f.profundidad_usd, sum(dentro))
        self.assertLess(len(dentro), len(l.asks))
        ancho = escaner.evaluar(observacion("BTC", libro=l), CORTE, Ajustes(banda_pb=D(100)))
        self.assertGreater(ancho.profundidad_usd, f.profundidad_usd)

    def test_nocional_y_ventana_coinciden_con_el_motor(self):
        self.assertEqual(Ajustes().nocional_usd, NOTIONAL_MAX)
        self.assertEqual(Ajustes().velas_requeridas, VENTANA)


class Exclusiones(unittest.TestCase):
    def estado(self, **cambios):
        return escaner.evaluar(observacion("BTC", **cambios), CORTE, Ajustes())

    def test_motivos_concretos(self):
        casos = {
            "sin_datos": dict(velas=()),
            "sin_marcas_recientes": dict(velas=velas(corte=CORTE - 120)),
            "historial_incompleto": dict(velas=velas(n=12)),
            "hueco_en_velas": dict(velas=velas(saltar=(CORTE - 600,))),
            "observacion_liviana": dict(etapa=1),
            "sin_libro": dict(libro=None),
            "libro_vencido": dict(libro=libro(edad=31)),
            "libro_incompleto": dict(libro=Libro(CORTE - 1, (), libro().asks)),
            "profundidad_insuficiente": dict(libro=libro(fondo=200)),
        }
        for estado, cambios in casos.items():
            with self.subTest(estado=estado):
                f = self.estado(**cambios)
                self.assertEqual(f.estado, estado)
                self.assertTrue(f.motivo)
                self.assertIsNone(f.costo_pb)
        self.assertEqual(self.estado(libro=libro(edad=30)).estado, "apto")
        cruzado = libro()
        self.assertEqual(self.estado(libro=Libro(cruzado.t, cruzado.asks, cruzado.bids)).estado, "libro_incompleto")

    def test_mercado_cerrado_libro_viejo_o_hueco_no_frenan_a_los_demas(self):
        obs = [observacion("CERRADO", velas=velas(corte=CORTE - 600)), observacion("VIEJO", libro=libro(edad=400)),
               observacion("HUECO", velas=velas(saltar=(CORTE - 120,))), observacion("OK1"), observacion("OK2", rango=0.2)]
        r = escaner.clasificar(obs, CORTE, Ajustes())
        self.assertEqual([f.simbolo for f in r.aptos], ["OK2", "OK1"])
        motivos = {f.simbolo: f.motivo for f in r.filas if not f.apto}
        self.assertIn("mercado cerrado", motivos["CERRADO"])
        self.assertIn("libro vencido", motivos["VIEJO"])
        self.assertIn("hueco", motivos["HUECO"])
        self.assertEqual(len(r.datos()), 5)

    def test_conversion_y_minimos(self):
        yen = catalogo.normalizar([mercado("JPY", "forex", "veranta", coin="USDJPY")], clases_habilitadas=("forex",),
                                  friccion_pb={"forex": D("0.5")})[0][0]
        f = escaner.evaluar(Observacion(yen, velas(), libro(), 2), CORTE, Ajustes(clases=("forex",)))
        self.assertEqual(f.estado, "conversion_sin_verificar")
        grande = catalogo.normalizar([mercado("BIG", min_size=1000)])[0][0]
        self.assertEqual(escaner.evaluar(Observacion(grande, velas(), libro(), 2), CORTE, Ajustes()).estado, "minimo_superior")


class Sensibilidad(unittest.TestCase):
    def setUp(self):
        self.obs = [observacion(f"M{i}", rango=0.01 * (1 + (i * 7) % 9), spread_pb=1 + (i * 3) % 5,
                                fondo=15000 + 9000 * ((i * 5) % 7)) for i in range(12)]

    def test_variar_los_pesos_es_reproducible(self):
        variantes = [(45, 25, 30), (25, 45, 30), (35, 25, 40), (40, 40, 20), (100, 0, 0), (0, 100, 0), (0, 0, 100)]
        uno = escaner.sensibilidad(self.obs, CORTE, Ajustes(), variantes)
        dos = escaner.sensibilidad(list(reversed(self.obs)), CORTE, Ajustes(), variantes)
        self.assertEqual(uno, dos)
        self.assertEqual(len(uno["base"]), 5)
        for v in uno["variantes"][:4]:
            self.assertGreaterEqual(v["en_comun"], 3)     # cambios de 10 puntos no vuelcan la lista
        self.assertNotEqual(uno["variantes"][4]["candidatos"], uno["variantes"][6]["candidatos"])

    def test_abaratar_un_mercado_no_lo_hace_bajar(self):
        base = escaner.clasificar(self.obs, CORTE, Ajustes())
        for i, o in enumerate(self.obs):
            mejor = self.obs[:i] + [Observacion(o.mercado, o.velas, libro(spread_pb=D("0.5"), fondo=o.libro.bids[0][0] * o.libro.bids[0][1]), 2)] + self.obs[i + 1:]
            self.assertLessEqual(escaner.clasificar(mejor, CORTE, Ajustes()).fila(o.mercado.simbolo).puesto,
                                 base.fila(o.mercado.simbolo).puesto)

    def test_ajustes_validos_y_archivo_de_ejemplo(self):
        self.assertEqual(escaner.cargar_ajustes(BASE / "escaner.ejemplo.json"), Ajustes())
        for malo in (dict(peso_costo=31), dict(candidatos=6), dict(cupo_libros=65), dict(historial_por_minuto=31),
                     dict(nocional_usd=D(5000)), dict(clases=("futuros",)), dict(velas_movimiento=30),
                     dict(clases_por_mercado={"binance|XUSDT": "futuro"}), dict(clases_por_mercado={"DOGE": "cripto"})):
            with self.subTest(malo=malo):
                self.assertRaises(ValueError, Ajustes, **malo)
        with tempfile.TemporaryDirectory() as d:
            ruta = Path(d) / "escaner.json"
            for texto in ('{"peso_x": 1}', '{"candidatos": "5"}', '[1]', '{"friccion_pb": {"otra": 1}}'):
                ruta.write_text(texto, encoding="utf-8")
                self.assertRaises(ValueError, escaner.cargar_ajustes, ruta)
            ruta.write_text('{"peso_movimiento": 40, "peso_liquidez": 30, "banda_pb": 20, '
                            '"clases_por_mercado": {"binance|DOGEUSDT": "cripto"}}', encoding="utf-8")
            propios = escaner.cargar_ajustes(ruta)
            self.assertEqual((propios.banda_pb, propios.clases_por_mercado), (20, {"binance|DOGEUSDT": "cripto"}))


class Respuesta(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Catalogo(unittest.TestCase):
    def tearDown(self):
        instrumentos.REGISTRO.clear()

    def test_catalogo_real_sin_clase_publicada(self):
        """Instantánea del catálogo público del 24/12/2026: doce campos y ninguna clase."""
        info = catalogo.cargar_local(BASE / "catalogo_prueba.json")
        crudos = info["mercados"]
        self.assertEqual(len(crudos), 79)
        self.assertTrue(all(set(c) == set(catalogo.CAMPOS_OBLIGATORIOS) for c in crudos))
        mercados, descartes = catalogo.normalizar(crudos)
        por = {m.simbolo: m for m in mercados}
        self.assertEqual(descartes, [])
        self.assertEqual(sorted(m.simbolo for m in mercados if m.apto), ["BNB", "BTC", "ETH", "NAS100", "SOL", "SP500", "XRP"])
        c = catalogo.cobertura(mercados, descartes)
        self.assertEqual((c["publicados"], c["aptos_catalogo"], c["excluidos_por_motivo"]), (79, 7, {"clase sin verificar": 72}))
        self.assertEqual(set(c["prioritarios"].values()), {"apto"})
        # El Nasdaq se publica como XYZ100: conserva el nombre local y los datos del catálogo.
        nas = por["NAS100"]
        self.assertEqual((nas.id, nas.etiqueta, nas.proveedor, nas.codigo, nas.clase), ("composite|XYZ100", "XYZ100", "composite", "XYZ100", "indice"))
        self.assertEqual((por["SP500"].proveedor, por["SP500"].codigo), ("hyperliquid", "xyz:SP500"))
        self.assertEqual((por["BTC"].comision_pb, por["BTC"].swap_diario_pb, nas.comision_pb), (3, 3, D("0.25")))
        self.assertIsNone(por["BTC"].datos()["horario"])
        self.assertEqual((por["BTC"].minimo, por["BTC"].nocional_minimo, por["BTC"].tick), (D("0.001"), 10, D("1E-8")))

    def test_la_clase_nunca_sale_del_sufijo_usdt(self):
        mercados = catalogo.normalizar(catalogo.cargar_local(BASE / "catalogo_prueba.json")["mercados"])[0]
        por = {m.simbolo: m for m in mercados}
        for simbolo in ("XAU", "XAG", "CL", "NVDA", "TSLA", "QQQ", "DOGE"):
            m = por[simbolo]
            self.assertTrue(m.proveedor == "binance" and m.codigo.endswith("USDT"))
            self.assertEqual((m.clase, m.motivo, m.comision_pb), ("", "clase sin verificar: el catálogo no la publica", None))
        self.assertEqual((por["EUR"].codigo, por["JPY"].codigo, por["EUR"].motivo[:19]), ("EURUSD", "USDJPY", "clase sin verificar"))
        # Con la clase verificada a mano, cada uno toma los costos de su clase y no los de cripto.
        extra = {"binance|XAUUSDT": "materia_prima", "binance|NVDAUSDT": "accion", "binance|DOGEUSDT": "cripto"}
        por = {m.simbolo: m for m in catalogo.normalizar(catalogo.cargar_local(BASE / "catalogo_prueba.json")["mercados"],
                                                         clases_por_mercado=extra)[0]}
        self.assertEqual((por["XAU"].clase, por["XAU"].comision_pb, por["XAU"].motivo),
                         ("materia_prima", D("0.5"), "clase no habilitada: sesión y fricción sin verificar"))
        self.assertEqual((por["NVDA"].clase, por["NVDA"].swap_diario_pb), ("accion", D("1.5")))
        self.assertTrue(por["DOGE"].apto)
        self.assertEqual(por["TSLA"].clase, "")

    def test_categoria_del_catalogo_si_alguna_vez_se_publica(self):
        mercados = catalogo.normalizar([mercado("AAA", "crypto"), mercado("BBB", "indices"), mercado("CCC", "rara"), mercado("DDD", "")])[0]
        self.assertEqual([(m.simbolo, m.clase) for m in mercados], [("AAA", "cripto"), ("BBB", "indice"), ("CCC", ""), ("DDD", "")])

    def test_habilitar_una_clase_exige_costos_completos(self):
        crudos = simulacion.catalogo_simulado(7, otras_clases=True)
        forex = {"veranta|EURUSD": "forex", "veranta|USDJPY": "forex"}
        sin_friccion = {m.simbolo: m for m in catalogo.normalizar(crudos, ("cripto", "indice", "forex"), None, forex)[0]}
        self.assertEqual(sin_friccion["EUR"].motivo, "costos sin verificar")
        completos = {m.simbolo: m for m in catalogo.normalizar(crudos, ("cripto", "indice", "forex"),
                                                                {**catalogo.FRICCION_PB, "forex": D("0.5")}, forex)[0]}
        self.assertTrue(completos["EUR"].apto and completos["EUR"].cotiza_usd)
        self.assertFalse(completos["JPY"].cotiza_usd)

    def test_no_duplica_el_subyacente_ni_mezcla_proveedores(self):
        crudos = [mercado("BTC", proveedor="bybit", default_venue=False), mercado("BTC"),
                  mercado("ETH", proveedor="fpx"), mercado("SOL", trading_enabled=False),
                  mercado("XRP", reduce_only=True), mercado("ADA", proveedor="otro")]
        por = {m.id: m for m in catalogo.normalizar(crudos)[0]}
        self.assertTrue(por["binance|BTCUSDT"].apto)
        self.assertEqual(por["bybit|BTCUSDT"].motivo, "duplicado: mismo subyacente que binance|BTCUSDT")
        self.assertEqual(por["fpx|ETHUSDT"].motivo, "proveedor retirado")
        self.assertEqual(por["binance|SOLUSDT"].motivo, "operación deshabilitada en el catálogo")
        self.assertEqual(por["binance|XRPUSDT"].motivo, "solo reducción en el catálogo")
        self.assertEqual(por["otro|ADAUSDT"].motivo, "proveedor fuera de la lista documentada")

    def test_entradas_ilegibles_se_informan_sin_completar(self):
        malo = mercado("BTC")
        del malo["min_size"]
        mercados, descartes = catalogo.normalizar([malo, "texto", mercado("ETH", tick_size="x"), mercado("SOL")])
        self.assertEqual([m.simbolo for m in mercados], ["SOL"])
        self.assertEqual(len(descartes), 3)
        self.assertIn("min_size", descartes[0]["motivo"])
        c = catalogo.cobertura(mercados, descartes)
        self.assertEqual((c["publicados"], c["aptos_catalogo"], c["ilegibles"]), (4, 1, 3))
        self.assertEqual(c["prioritarios"]["NAS100"], "no publicado")

    def test_descarga_publica_sin_credenciales(self):
        pedidos = []

        def abrir(pedido, timeout):
            pedidos.append(pedido)
            return Respuesta(json.dumps({"data": simulacion.catalogo_simulado(8)}).encode())
        r = catalogo.descargar(abrir)
        self.assertEqual((r["origen"], len(r["mercados"]), r["avisos"]), ("sandbox", 8, []))
        p = pedidos[0]
        self.assertEqual(p.full_url, "https://sandbox.myfundedperpetuals.com/v1/markets")
        self.assertEqual(p.get_method(), "GET")
        self.assertNotIn("authorization", {k.lower() for k in p.headers})
        self.assertIsNone(p.data)

    def test_reintenta_con_pausa_y_no_insiste_ante_un_rechazo(self):
        esperas, intentos = [], []

        def limitado(pedido, timeout):
            intentos.append(1)
            if len(intentos) < 3:
                raise urllib.error.HTTPError(pedido.full_url, 429, "limite", {"Retry-After": "7"}, None)
            return Respuesta(b'{"data": [], "has_more": true}')
        r = catalogo.descargar(limitado, esperas.append)
        self.assertEqual(esperas, [7.0, 7.0])
        self.assertIn("has_more", r["avisos"][0])

        def prohibido(pedido, timeout):
            intentos.append(1)
            raise urllib.error.HTTPError(pedido.full_url, 403, "no", {}, None)
        intentos.clear()
        self.assertRaises(catalogo.CatalogoNoDisponible, catalogo.descargar, prohibido, esperas.append)
        self.assertEqual(len(intentos), 1)

        def caido(pedido, timeout):
            raise urllib.error.URLError("sin red")
        self.assertRaises(catalogo.CatalogoNoDisponible, catalogo.descargar, caido, lambda s: None, 2, lambda: 0)
        for cuerpo in (b"no es json", b'{"otra": 1}', b"[]"):
            self.assertRaises(catalogo.CatalogoNoDisponible, catalogo.descargar, lambda p, timeout: Respuesta(cuerpo))

    def test_catalogo_local_debe_declararse_de_prueba(self):
        local = catalogo.cargar_local(BASE / "catalogo_prueba.json")
        self.assertEqual(local["origen"], "prueba_local")
        with tempfile.TemporaryDirectory() as d:
            ruta = Path(d) / "c.json"
            ruta.write_text(json.dumps({"data": simulacion.catalogo_simulado(3)}), encoding="utf-8")
            self.assertRaises(catalogo.CatalogoNoDisponible, catalogo.cargar_local, ruta)
            self.assertRaises(catalogo.CatalogoNoDisponible, catalogo.cargar_local, Path(d) / "no-existe.json")

    def test_alta_en_el_motor_con_costos_del_catalogo(self):
        crudos = simulacion.catalogo_simulado(8, otras_clases=True)
        mercados = catalogo.normalizar(crudos, clases_por_mercado=simulacion.clases_simuladas(crudos))[0]
        catalogo.registrar_en_motor(mercados)
        self.assertEqual(sorted(instrumentos.REGISTRO), ["BNB", "BTC", "ETH", "NAS100", "SIM001", "SOL", "SP500", "XRP"])
        btc = instrumentos.ficha("BTC")
        self.assertEqual((btc.proveedor, btc.simbolo, btc.comision, btc.friccion), ("binance", "BTCUSDT", D("0.0003"), D("0.0002")))
        self.assertEqual(btc.swap, D("0.0003") / 24)
        self.assertEqual(instrumentos.ficha("NAS100"), instrumentos.INDICES["NAS100"])
        self.assertRaises(ValueError, instrumentos.ficha, "XAU")
        self.assertRaises(ValueError, instrumentos.ficha, "BTCUSD")
        for nombre in ("NQ", "MNQ", "mnq", "con espacio", ""):
            self.assertRaises(ValueError, instrumentos.registrar, nombre, btc)
        self.assertRaises(ValueError, instrumentos.registrar, "CARO", instrumentos.Instrumento("binance", "X", "cripto perpetuo", D("0.5"), D(0), D(0)))

    def test_el_modo_manual_no_cambia(self):
        self.assertEqual(instrumentos.ficha("BTCUSDT").simbolo, "BTCUSDT")
        self.assertEqual(instrumentos.seleccionar(""), ("NAS100", "BTCUSDT", "ETHUSDT"))
        self.assertRaises(ValueError, instrumentos.seleccionar, "NQ")


if __name__ == "__main__":
    unittest.main()
