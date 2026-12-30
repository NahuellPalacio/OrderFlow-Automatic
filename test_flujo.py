"""Plano de datos del escáner con proveedor y reloj simulados. Sin red ni credenciales."""
from decimal import Decimal as D
import json
import queue
import time
import unittest

import catalogo
import escaner
import flujo
from flujo import Almacen, ClienteFlujo, Cuota, CuotaAgotada
import instrumentos
from motor import Vela
import simulacion
from simulacion import LENTA, Montaje, Reloj

CLAVE = ("binance", "BTCUSDT")
M0 = 1798200000          # minuto exacto


def ms(segundos):
    return int((M0 + segundos) * 1000)


class Velas(unittest.TestCase):
    def test_agrega_marcas_por_minuto_utc(self):
        a = Almacen()
        for seg, px in ((1, "100"), (20, "103"), (40, "99"), (59.9, "101"), (60, "102"), (119, "104")):
            a.tick(CLAVE, "mark", D(px), ms(seg))
        velas, libro, _ = a.instantanea(M0 + 120, [CLAVE])[CLAVE]
        self.assertEqual(velas, ((M0, D(100), D(103), D(99), D(101)), (M0 + 60, D(102), D(104), D(102), D(104))))
        self.assertIsNone(libro)

    def test_solo_la_marca_arma_velas(self):
        a = Almacen()
        a.tick(CLAVE, "mark", D(100), ms(1))
        a.tick(CLAVE, "last", D(250), ms(2))
        a.tick(CLAVE, "mid", D(50), ms(3))
        a.tick(CLAVE, "otro", D(999), ms(4))
        velas, _, otros = a.instantanea(M0 + 60, [CLAVE])[CLAVE]
        self.assertEqual(velas, ((M0, D(100), D(100), D(100), D(100)),))
        self.assertEqual(otros, {"last": (D(250), ms(2)), "mid": (D(50), ms(3))})

    def test_marcas_fuera_de_orden_dentro_del_minuto(self):
        a = Almacen()
        for seg, px in ((30, "105"), (5, "100"), (50, "102"), (45, "110")):
            a.tick(CLAVE, "mark", D(px), ms(seg))
        self.assertEqual(a.instantanea(M0 + 60, [CLAVE])[CLAVE][0], ((M0, D(100), D(110), D(100), D(102)),))

    def test_instantanea_inmutable_y_sin_vela_futura(self):
        a = Almacen()
        a.tick(CLAVE, "mark", D(100), ms(10))
        a.tick(CLAVE, "mark", D(101), ms(61))          # minuto siguiente, todavía abierto
        foto = a.instantanea(M0 + 60, [CLAVE])
        self.assertEqual([v[0] for v in foto[CLAVE][0]], [M0])
        a.tick(CLAVE, "mark", D(500), ms(59))          # llega tarde para un minuto ya cerrado
        a.tick(CLAVE, "mark", D(102), ms(90))
        self.assertEqual(foto[CLAVE][0], ((M0, D(100), D(100), D(100), D(100)),))
        self.assertEqual(a.tardios, 1)
        despues = a.instantanea(M0 + 120, [CLAVE])[CLAVE][0]
        self.assertEqual(despues[0], (M0, D(100), D(100), D(100), D(100)))
        self.assertEqual(despues[1], (M0 + 60, D(101), D(102), D(101), D(102)))

    def test_historico_repara_huecos_sin_duplicar_minutos(self):
        a = Almacen()
        a.tick(CLAVE, "mark", D(100), ms(10))
        a.tick(CLAVE, "mark", D(103), ms(130))
        v = Vela(D(7), D(9), D(6), D(8))
        self.assertEqual(a.historial(CLAVE, {M0: v, M0 + 60: v, M0 + 120: v}), 1)
        self.assertEqual(a.duplicados, 2)
        velas = a.instantanea(M0 + 180, [CLAVE])[CLAVE][0]
        self.assertEqual([x[0] for x in velas], [M0, M0 + 60, M0 + 120])
        self.assertEqual((velas[0][4], velas[1][4], velas[2][4]), (D(100), D(8), D(103)))

    def test_minuto_visto_a_medias_solo_lo_completa_el_historico(self):
        a = Almacen()
        a.tick(CLAVE, "mark", D(100), ms(40))
        a.invalidar(M0 + 45, M0 + 70)                 # corte de conexión entre el segundo 45 y el 70
        a.tick(CLAVE, "mark", D(101), ms(50))
        a.tick(CLAVE, "mark", D(102), ms(80))
        a.tick(CLAVE, "mark", D(103), ms(125))
        self.assertEqual([v[0] for v in a.instantanea(M0 + 180, [CLAVE])[CLAVE][0]], [M0 + 120])
        self.assertEqual(a.omitidos, 2)
        v = Vela(D(1), D(1), D(1), D(1))
        a.historial(CLAVE, {M0: v, M0 + 60: v})
        self.assertEqual([x[0] for x in a.instantanea(M0 + 180, [CLAVE])[CLAVE][0]], [M0, M0 + 60, M0 + 120])

    def test_marcas_retenidas_al_suscribir_no_arman_velas(self):
        a = Almacen()
        a.invalidar(M0 + 10, M0 + 10)                  # conexión en el segundo 10 del minuto
        a.tick(CLAVE, "mark", D(55), ms(-600))         # marca vieja que el servidor repite al suscribir
        a.tick(CLAVE, "mark", D(56), ms(20))           # minuto de la conexión: visto a medias
        a.tick(CLAVE, "mark", D(57), ms(70))           # primer minuto completo
        self.assertEqual(a.omitidos, 2)
        self.assertEqual(a.instantanea(M0 + 120, [CLAVE])[CLAVE][0], ((M0 + 60, D(57), D(57), D(57), D(57)),))

    def test_libro_es_instantanea_completa_y_no_retrocede(self):
        a = Almacen()
        a.libro(CLAVE, ms(10), ((D(99), D(1)),), ((D(101), D(1)),))
        a.libro(CLAVE, ms(5), ((D(1), D(1)),), ((D(2), D(1)),))
        self.assertEqual(a.instantanea(M0 + 60, [CLAVE])[CLAVE][1].bids, ((D(99), D(1)),))
        a.olvidar_libro(CLAVE)
        self.assertIsNone(a.instantanea(M0 + 60, [CLAVE])[CLAVE][1])


class Cuotas(unittest.TestCase):
    def test_nunca_supera_el_ritmo_por_minuto(self):
        reloj = Reloj(0)
        c = Cuota(24, monotono=reloj.ahora)
        horas = []
        for _ in range(100):
            reloj.avanzar(c.espera())
            c.tomar()
            horas.append(reloj.ahora())
        self.assertEqual((horas[23], horas[24]), (0, 60))      # 24 seguidos y después espera
        otra = Cuota(24, monotono=reloj.ahora)
        for _ in range(24):
            otra.tomar()
        self.assertRaises(CuotaAgotada, otra.tomar)
        for t in horas:
            self.assertLessEqual(sum(1 for x in horas if t <= x < t + 60), 24)
        self.assertEqual(c.usadas, 100)
        self.assertRaises(ValueError, Cuota, 31)

    def test_respeta_la_pausa_que_pide_el_servidor(self):
        reloj = Reloj(0)
        c = Cuota(24, monotono=reloj.ahora)
        c.frenar(9)
        self.assertEqual(c.espera(), 9)
        self.assertRaises(CuotaAgotada, c.tomar)
        reloj.avanzar(9)
        c.tomar()


class Cobertura(unittest.TestCase):
    def mercados(self, n):
        crudos = simulacion.catalogo_simulado(n)
        return catalogo.normalizar(crudos, clases_por_mercado=simulacion.clases_simuladas(crudos))[0]

    def test_ocho_y_treinta_y_dos_entran_completos(self):
        for n in (8, 32, 60):
            self.assertEqual(len(flujo.etapa_dos(self.mercados(n), 60, M0, escaner.Ajustes())), n)

    def test_mas_de_sesenta_y_cuatro_rota_de_forma_reproducible(self):
        mercados = self.mercados(90)
        aj = escaner.Ajustes()
        movimientos = {m.simbolo: D(i % 11) for i, m in enumerate(mercados)}
        uno = flujo.etapa_dos(mercados, 60, M0, aj, movimientos, ["SIM070"])
        dos = flujo.etapa_dos(list(reversed(mercados)), 60, M0, aj, dict(reversed(list(movimientos.items()))), ["SIM070"])
        self.assertEqual(uno, dos)
        self.assertEqual((len(uno), len(set(uno))), (60, 60))
        self.assertEqual(uno[0], "SIM070")                          # la posición abierta entra primero
        self.assertTrue(set(catalogo.PRIORITARIOS) <= set(uno))
        vistos = set()
        for giro in range(40):
            vistos |= set(flujo.etapa_dos(mercados, 60, M0 + giro * 300, aj, movimientos, ["SIM070"]))
        self.assertEqual(len(vistos), 90)                           # nadie queda siempre fuera
        self.assertNotEqual(uno, flujo.etapa_dos(mercados, 60, M0 + 300, aj, movimientos, ["SIM070"]))
        self.assertEqual(uno, flujo.etapa_dos(mercados, 60, M0 + 299, aj, movimientos, ["SIM070"]))


class Protocolo(unittest.TestCase):
    def tearDown(self):
        instrumentos.REGISTRO.clear()

    def test_el_libro_del_corte_es_el_ultimo_hasta_el_cierre_del_minuto(self):
        a = Almacen()
        lado = [{"px": "100", "sz": "1", "n": 1}]
        for seg, px in ((50, "100"), (59.5, "101"), (61.5, "102"), (130, "103")):
            a.libro(CLAVE, ms(seg), [{"px": px, "sz": "1", "n": 1}], lado)
        # Aunque el corte se procese tarde, no ve libros posteriores a su minuto.
        for corte, precio, hora in ((M0 + 60, 101, 59.5), (M0 + 120, 102, 61.5), (M0 + 180, 103, 130)):
            libro = a.instantanea(corte, [CLAVE])[CLAVE][1]
            self.assertEqual((libro.bids[0][0], libro.t), (D(precio), ms(hora) / 1000))
            self.assertGreaterEqual(corte - libro.t, 0)
        self.assertIsNone(a.instantanea(M0, [CLAVE])[CLAVE][1])

    def test_historico_rechazado_dice_por_que_y_se_reintenta_al_minuto(self):
        mo = Montaje(3)
        original = mo.cliente.pedir

        def con_una_vela_abierta(metodo, carga, plazo=15.0):
            r = original(metodo, carga, plazo)
            if carga["symbol"] == "BTCUSDT" and not abiertas:
                abiertas.append(True)
                r["result"][-1]["isFinal"] = False
            return r

        abiertas = []
        mo.cliente.pedir = con_una_vela_abierta
        corte = mo.fuente.preparar()
        motivo = mo.fuente.estado()["sin_historial"]["BTC"]
        self.assertIn("Vela duplicada o sin cerrar [30 de 30 velas, 1 sin cerrar desde", motivo)
        for _ in range(3):
            mo.fuente.esperar(corte + 2)
            obs = mo.fuente.instantanea(corte)
            corte += 60
        self.assertEqual(mo.fuente.estado()["sin_historial"], {})
        self.assertEqual(len(obs["BTC"].velas) >= 30, True)

    @LENTA
    def test_suscripciones_agrupadas_por_proveedor_y_dentro_de_los_limites(self):
        for n in (8, 32, 90):
            with self.subTest(catalogo=n):
                mo = Montaje(n)
                enviados = []
                envio = mo.cliente._enviar
                mo.cliente._enviar = lambda c: (enviados.append(c), envio(c))[1]
                corte = mo.fuente.preparar()
                mo.fuente.esperar(corte + 2)
                obs = mo.fuente.instantanea(corte)
                subs = [c for c in enviados if c["op"] == "sub"]
                self.assertTrue(all(len(c["payload"]["symbols"]) <= 32 and len(c["payload"]["providers"]) == 1 for c in subs))
                self.assertEqual({c["channel"] for c in subs}, {"ticks", "books"})
                self.assertEqual(sum(len(c["payload"]["symbols"]) for c in subs if c["channel"] == "ticks"), n)
                self.assertLessEqual(mo.servidor.max_libros, 60)
                self.assertEqual((mo.servidor.subs_grandes, mo.servidor.rechazos_cuota, mo.servidor.conexiones), (0, 0, 1))
                estado = mo.fuente.estado()
                self.assertEqual((estado["publicados"], estado["etapa2"], estado["etapa1"]), (n, min(n, 60), max(0, n - 60)))
                r = escaner.clasificar(obs.values(), corte, mo.ajustes)
                self.assertEqual(len(r.aptos), min(n, 60))
                livianos = [f for f in r.filas if f.etapa == 1]
                self.assertEqual(len(livianos), max(0, n - 60))
                self.assertFalse(any(f.apto for f in livianos))        # sin libro no entran al ranking
                # El histórico inicial nunca supera 30 pedidos en un minuto cualquiera.
                horas = mo.servidor.historiales
                self.assertTrue(all(sum(1 for x in horas if t <= x < t + 60) <= 30 for t in horas))

    def test_velas_del_canal_iguales_a_las_del_historico(self):
        mo = Montaje(8)
        corte = mo.fuente.preparar()
        for _ in range(4):
            corte += 60
            mo.fuente.esperar(corte + 2)
            obs = mo.fuente.instantanea(corte)
        velas = obs["BTC"].velas
        self.assertEqual(len(velas), 35)                # 30 del histórico y 5 armadas con marcas
        for t, o, h, l, c in velas:
            self.assertEqual((o, h, l, c), mo.mercado.vela("BTC", t))     # marca, no último cruce ni punto medio
        self.assertEqual(obs["BTC"].libro.bids[0][0] < obs["BTC"].libro.asks[0][0], True)
        self.assertEqual(mo.almacen.invalidos, 0)

    def test_cuadros_desconocidos_y_eventos_ilegibles_no_rompen(self):
        mo = Montaje(8)
        c = mo.cliente
        token = next(t for t, i in c._tokens.items()) if c._tokens else None
        mo.fuente.preparar()
        token = next(t for t, i in c._tokens.items() if c._subs[i]["canal"] == "ticks")
        for cuadro in ({"op": "novedad"}, {"sin": "op"}, [1, 2], {"op": "events", "sub": "ajeno", "events": [{}]},
                       {"op": "events", "sub": token, "events": [{"provider": "binance"}, {"provider": "binance", "symbol": "BTCUSDT", "kind": "mark", "price": "abc", "time": 1}]},
                       {"op": "snapshot_end", "id": 1}, {"op": "res", "id": 99999, "result": 1}):
            c.procesar(cuadro)
        self.assertEqual(mo.almacen.invalidos, 2)
        self.assertIsNone(c.fatal)
        # Un cuadro que ni siquiera es JSON, o con una forma imprevista, tampoco tira la conexión.
        for crudo in ("esto no es json", json.dumps({"op": "events", "sub": token, "events": 7})):
            c._aplicar(crudo)
        self.assertEqual((mo.almacen.invalidos, c.reconexiones, c._caido), (4, 0, False))
        # Un libro con niveles ilegibles se descarta recién al interpretarlo y no rompe el corte.
        libros = next(t for t, i in c._tokens.items() if c._subs[i]["canal"] == "books" and c._subs[i]["proveedor"] == "binance")
        c.procesar({"op": "events", "sub": libros, "events": [
            {"provider": "binance", "symbol": "BTCUSDT", "time": int(mo.reloj.ahora() * 1000) + 5000, "bids": [{"px": "x"}], "asks": []}]})
        corte = (int(mo.reloj.ahora()) // 60 + 1) * 60
        mo.fuente.esperar(corte + 2)
        self.assertIsNotNone(mo.fuente.instantanea(corte)["ETH"].libro)

    def test_rechazo_de_suscripcion_queda_como_fuente_sin_cobertura(self):
        mo = Montaje(8)
        corte = mo.fuente.preparar()
        ident = next(i for i, s in mo.cliente._subs.items() if s["canal"] == "books" and s["proveedor"] == "composite")
        mo.cliente.procesar({"op": "sub_err", "id": ident, "error": {"reason": "unknown market"}})
        mo.fuente.instantanea(corte)
        self.assertEqual(mo.fuente.estado()["sin_cobertura"], {"NAS100": "unknown market"})
        self.assertEqual(mo.cliente.reintentar_rechazos(), 0)
        ident = next(i for i, s in mo.cliente._subs.items() if s["canal"] == "ticks" and s["proveedor"] == "hyperliquid")
        mo.cliente.procesar({"op": "sub_err", "id": ident, "error": {"reason": "capacity exceeded, retry shortly"}})
        self.assertEqual(mo.cliente.reintentar_rechazos(), 1)       # los momentáneos se vuelven a pedir

    @LENTA
    def test_cuota_agotada_no_insiste_y_no_bloquea(self):
        mo = Montaje(8)
        mo.servidor.cuota_historial = 3
        corte = mo.fuente.preparar()
        self.assertEqual(len(mo.servidor.historiales), 3)
        self.assertEqual(mo.servidor.rechazos_cuota, 1)             # un solo rechazo: después espera
        mo.fuente.esperar(corte + 2)
        obs = mo.fuente.instantanea(corte)
        r = escaner.clasificar(obs.values(), corte, mo.ajustes)
        self.assertEqual(len(r.aptos), 3)
        self.assertEqual(sum(f.estado in ("historial_incompleto", "hueco_en_velas") for f in r.filas), 5)
        self.assertEqual(mo.fuente.estado()["historial_pendiente"], 5)
        for _ in range(3):
            corte += 60
            mo.fuente.esperar(corte + 2)
            obs = mo.fuente.instantanea(corte)
        self.assertEqual(len(escaner.clasificar(obs.values(), corte, mo.ajustes).aptos), 8)
        horas = mo.servidor.historiales
        self.assertTrue(all(sum(1 for x in horas if t <= x < t + 60) <= 3 for t in horas))

    @LENTA
    def test_reconexion_sin_duplicar_minutos(self):
        mo = Montaje(8, caidas=[(400, 470)])
        corte = mo.fuente.preparar()
        vistos = []
        for _ in range(12):
            corte += 60
            mo.fuente.esperar(corte + 2)
            obs = mo.fuente.instantanea(corte)
            vistos.append(len(escaner.clasificar(obs.values(), corte, mo.ajustes).aptos))
        self.assertEqual(mo.cliente.reconexiones, 1)
        self.assertEqual(mo.servidor.conexiones, 2)
        self.assertIn(0, vistos)                                    # durante el corte nadie es apto
        self.assertEqual(vistos[-1], 8)                             # reparado por histórico
        for s in ("BTC", "NAS100"):
            tiempos = [v[0] for v in obs[s].velas]
            self.assertEqual(len(tiempos), len(set(tiempos)))
            self.assertTrue(all(b - a == 60 for a, b in zip(tiempos, tiempos[1:])))
            for t, o, h, l, c in obs[s].velas:
                self.assertEqual((o, h, l, c), mo.mercado.vela(s, t))
        self.assertEqual(mo.servidor.rechazos_cuota, 0)

    def test_rechazo_de_credenciales_no_reintenta_en_bucle(self):
        class Rechazo(Exception):
            response = type("R", (), {"status_code": 401})()
        esperas = []
        c = ClienteFlujo(lambda: None, Almacen(), Cuota(24), dormir=esperas.append)
        c._ws = type("W", (), {"close": lambda self: None})()
        self.assertFalse(c._caer(Rechazo()))
        self.assertEqual(esperas, [])
        self.assertIn("clave de prueba", str(c.fatal))
        self.assertRaises(flujo.ErrorFlujo, c.bombear)

    @LENTA
    def test_caida_larga_reintenta_con_retroceso_y_al_final_se_detiene(self):
        mo = Montaje(8, caidas=[(100, 10 ** 6)])
        mo.reloj.avanzar(150)
        intentos = mo.servidor.conexiones
        horas = []
        with self.assertRaises(flujo.ErrorFlujo):
            for _ in range(2000):
                antes = mo.cliente._proximo
                mo.cliente.bombear()
                if mo.cliente._proximo != antes:
                    horas.append(mo.reloj.ahora())
                mo.reloj.avanzar(1)
        pausas = [b - a for a, b in zip(horas, horas[1:])]
        self.assertEqual(pausas[:5], [1, 2, 4, 8, 16])              # retroceso exponencial
        self.assertEqual(max(pausas), 30)                           # con tope de 30 segundos
        self.assertEqual(mo.servidor.conexiones, intentos)          # nunca llegó a conectar
        self.assertGreater(horas[-1] - horas[0], 540)               # insiste unos diez minutos

    def test_hilo_lector_procesa_sin_bloquear_al_piloto(self):
        cola = queue.Queue()

        class Socket:
            enviados = []

            def send(self, texto):
                self.enviados.append(json.loads(texto))

            def recv(self, timeout=None):
                cuadro = cola.get(timeout=5)
                if cuadro is None:
                    raise ConnectionError("fin")
                return json.dumps(cuadro)

            def close(self):
                cola.put(None)
        almacen = Almacen()
        # Reloj anclado en M0: con la hora real, la marca de prueba queda en el pasado y se descarta.
        arranque = time.monotonic()
        c = ClienteFlujo(Socket, almacen, Cuota(24), reloj=lambda: M0 + time.monotonic() - arranque)
        c.desear("ticks", [CLAVE])
        c.conectar()
        c.iniciar_hilo()
        ident = Socket.enviados[0]["id"]
        cola.put({"op": "sub_ok", "id": ident, "sub": "s1"})
        cola.put({"op": "events", "sub": "s1", "events": [
            {"provider": "binance", "symbol": "BTCUSDT", "kind": "mark", "price": "100", "time": ms(3600)}]})
        cola.put({"op": "res", "id": ident + 1, "result": 1798200000000})
        self.assertEqual(c.hora_servidor(), 1798200000.0)
        self.assertEqual(almacen.ticks, 1)
        c.cerrar()
        c._hilo.join(timeout=5)
        self.assertFalse(c._hilo.is_alive())


if __name__ == "__main__":
    unittest.main()
