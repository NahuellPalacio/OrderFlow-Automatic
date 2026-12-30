"""Parcial, protección faltante o stop rechazado: se detecta el riesgo y se ejecuta la política
de emergencia. Cancelación concurrente con fill o TP/SL: sin posición inversa ni falsa
confirmación de cierre. Controles del operador: Pausar entradas y Cerrar y bloquear."""
from decimal import Decimal as D
import unittest

from ejecucion.errores import EscrituraBloqueada
from ejecucion.modos import LIVE_READ_ONLY

from .base import CUENTA, Caso


class Proteccion(Caso):
    def abrir(self, **kw):
        self.montar(**kw)
        self.conectar()
        resultado = self.entrar()
        self.entregar()
        return resultado

    def pasar_la_gracia(self):
        self.reloj.avanzar(self.config.ejecucion.gracia_proteccion_s + 1)
        self.ej.tick()
        self.entregar()

    def test_proteccion_confirmada_con_ids_lado_cantidad_y_precios(self):
        self.abrir()
        i = self.viva()
        self.assertEqual(i["estado"], "PROTEGIDA")
        evento = self.de_tipo("EJ_PROTECCION")[0]
        self.assertEqual(evento["estado"], "CONFIRMADA")
        self.assertEqual((evento["sl"]["order_id"], evento["tp"]["order_id"]), (i["sl_order_id"], i["tp_order_id"]))
        self.assertEqual(D(evento["sl"]["cantidad"]), D(i["llenado"]))
        self.assertEqual(D(evento["tp"]["cantidad"]), D(i["llenado"]))
        self.assertEqual((D(evento["sl"]["precio"]), D(evento["tp"]["precio"])), (D(i["stop"]), D(i["objetivo"])))
        self.assertIn("No garantiza", evento["nota"])
        sl = self.pf.ordenes[i["sl_order_id"]]
        self.assertEqual((sl["side"], sl["reduce_only"], sl["parent_order_id"]), ("sell", True, i["order_id"]))
        cobertura = self.ej.estado()["cobertura"]
        self.assertTrue(cobertura["completa"])

    def test_fill_parcial_bloquea_y_vuelve_a_comprobar_la_cobertura(self):
        self.montar()
        self.conectar()
        self.pf.fraccion_llenado = "0.4"
        self.entrar()
        self.entregar()
        i = self.viva()
        self.assertEqual(i["estado"], "PARCIAL")
        self.assertIn("EJ_FILL_PARCIAL", self.tipos())
        self.assertLess(D(i["llenado"]), D(i["cantidad"]))
        self.assertEqual(self.ej.estado()["cobertura"]["sl"]["cantidad"], D(i["llenado"]))   # cubre lo ejecutado
        self.reloj.avanzar(120)
        self.assertEqual(self.entrar(mercado="NAS100")["estado"], "VETADA")
        self.pf.fraccion_llenado = None
        self.pf.avanzar()                                  # se completa: las salidas crecen con la posición
        self.entregar()
        i = self.viva()
        self.assertEqual((i["estado"], D(i["llenado"])), ("PROTEGIDA", D(i["cantidad"])))
        self.assertEqual(self.ej.estado()["cobertura"]["sl"]["cantidad"], D(i["cantidad"]))
        self.assertEqual(len(self.libro.fills(i["id"], "ENTRADA")), 2)
        self.assertEqual(len(self.entradas_enviadas()), 1)
        self.assertNotIn("EJ_EMERGENCIA", self.tipos())

    def test_parcial_cuyas_salidas_no_crecen_se_restablece(self):
        self.montar()
        self.conectar()
        self.pf.fraccion_llenado = "0.4"
        self.entrar()
        self.entregar()
        self.pf.fraccion_llenado = None
        self.pf.sin_salidas = True                         # el resto se ejecuta y las salidas quedan cortas
        self.pf.avanzar()
        self.entregar()
        self.assertEqual(self.ej.estado()["cobertura"]["estado"], "PARCIAL")
        self.pasar_la_gracia()
        i = self.viva()
        self.assertEqual(i["estado"], "PROTEGIDA")
        cobertura = self.ej.estado()["cobertura"]
        self.assertTrue(cobertura["completa"])
        self.assertEqual(cobertura["sl"]["cantidad"], D(i["cantidad"]))
        cambio = self.pf.enviadas("PUT", "/v1/positions/")[0]["cuerpo"]
        self.assertEqual([o["kind"] for o in cambio["operations"]], ["cancel", "place", "cancel", "place"])
        self.assertTrue(self.libro.bloqueos()["INCIDENTE_PROTECCION"]["persistente"])

    def test_proteccion_faltante_se_restablece_sin_aumentar_ni_invertir(self):
        self.montar()
        self.conectar()
        self.pf.sin_salidas = True
        self.entrar()
        self.entregar()
        self.ej.tick()
        self.assertEqual(self.viva()["estado"], "LLENA")
        self.assertNotIn("EJ_EMERGENCIA", self.tipos())    # las salidas nativas pueden demorar unos segundos
        self.reloj.avanzar(120)
        self.assertEqual(self.entrar(mercado="NAS100")["estado"], "VETADA")
        self.pasar_la_gracia()
        i = self.viva()
        self.assertEqual(i["estado"], "PROTEGIDA")
        faltante = [e for e in self.de_tipo("EJ_PROTECCION") if e["estado"] == "FALTANTE"]
        self.assertEqual(len(faltante), 1)
        self.assertEqual(D(faltante[0]["cantidad_protegida"]), 0)
        self.assertEqual([e["accion"] for e in self.de_tipo("EJ_EMERGENCIA")], ["RESTABLECER_PROTECCION"])
        cambio = self.pf.enviadas("PUT", "/v1/positions/")[0]
        posicion = next(iter(self.pf.posiciones.values()))
        self.assertEqual(cambio["ruta"], f"/v1/positions/{posicion['id']}/exit-orders")
        cuerpo = cambio["cuerpo"]
        self.assertEqual(cuerpo["expected_position_size"], posicion["size"])
        self.assertEqual([(o["kind"], o["group"], o["size"]) for o in cuerpo["operations"]],
                         [("place", "sl", posicion["size"]), ("place", "tp", posicion["size"])])
        self.assertEqual((cuerpo["operations"][0]["price"], cuerpo["operations"][1]["price"]),
                         (D(i["stop"]), D(i["objetivo"])))
        self.assertEqual(len(self.entradas_enviadas()), 1)               # nunca una orden que aumente
        self.assertEqual(posicion["side"], "long")
        self.assertTrue(self.libro.bloqueos()["INCIDENTE_PROTECCION"]["persistente"])
        self.assertEqual(self.libro.incidentes(), [])                    # resuelto, y bloqueado hasta revisar

    def test_stop_rechazado_restablece_solo_el_stop(self):
        self.montar()
        self.conectar()
        self.pf.rechazar_stop = True
        self.entrar()
        self.entregar()
        self.assertEqual(self.ej.estado()["cobertura"]["estado"], "PARCIAL")
        self.assertIsNone(self.ej.estado()["cobertura"]["sl"]["order_id"])
        self.pasar_la_gracia()
        self.assertEqual(self.viva()["estado"], "PROTEGIDA")
        operaciones = self.pf.enviadas("PUT", "/v1/positions/")[0]["cuerpo"]["operations"]
        self.assertEqual([(o["kind"], o["group"]) for o in operaciones], [("place", "sl")])
        self.assertTrue(self.ej.estado()["cobertura"]["completa"])

    def test_si_no_se_puede_restablecer_se_cierra_la_exposicion(self):
        self.montar()
        self.conectar()
        self.pf.sin_salidas = True
        self.pf.rechazar_restablecer = True
        self.entrar()
        self.entregar()
        self.pasar_la_gracia()
        self.assertIsNone(self.viva())
        self.assertEqual([e["accion"] for e in self.de_tipo("EJ_EMERGENCIA")], ["CERRAR"])
        cierre = self.pf.enviadas("POST", "/v1/positions/")[0]
        self.assertTrue(cierre["ruta"].endswith("/close"))
        self.assertEqual(cierre["cuerpo"]["type"], "market")
        self.assertNotIn("size", cierre["cuerpo"])                        # cierre total de lo gestionado
        self.assertTrue(cierre["idem"])
        final = self.de_tipo("EJ_CIERRE")[-1]
        self.assertEqual((final["estado"], final["motivo"]), ("CONFIRMADO", "EMERGENCIA_SIN_PROTECCION"))
        self.assertEqual([p["status"] for p in self.pf.posiciones.values()], ["closed"])   # ni abierta ni inversa
        self.assertEqual(len(self.entradas_enviadas()), 1)
        self.assertIn("INCIDENTE_PROTECCION", self.libro.bloqueos())

    def test_sin_sesion_autorizada_solo_alerta_y_deja_el_incidente(self):
        self.montar()
        self.conectar()
        self.pf.sin_salidas = True
        self.entrar()
        self.entregar()
        self.aut._reducir = False                                         # sesión sin permiso de operar
        escrituras = len(self.pf.escrituras())
        self.pasar_la_gracia()
        self.assertEqual(len(self.pf.escrituras()), escrituras)
        self.assertEqual([e["accion"] for e in self.de_tipo("EJ_EMERGENCIA")], ["ALERTA_MANUAL"])
        self.assertEqual([x["clase"] for x in self.libro.incidentes()], ["EXPOSICION_SIN_PROTECCION"])
        self.assertEqual(self.viva()["estado"], "LLENA")
        self.assertIn("EXPOSICION_SIN_PROTECCION", self.ej.estado()["incidentes"])

    def test_sin_conexion_alerta_y_no_inventa_certeza(self):
        self.montar()
        self.conectar()
        self.pf.sin_salidas = True
        self.entrar()
        self.entregar()
        for _ in range(4):
            self.pf.fallar("GET", "/v1/orders", "caer")
        self.pasar_la_gracia()
        alerta = self.de_tipo("EJ_EMERGENCIA")[0]
        self.assertEqual(alerta["accion"], "ALERTA_MANUAL")
        self.assertIn("Sin conexión", alerta["resultado"])
        self.assertEqual(self.pf.enviadas("PUT"), [])
        self.assertEqual(len(self.libro.incidentes()), 1)
        self.assertTrue(self.libro.bloqueos()["INCIDENTE_PROTECCION"]["persistente"])
        self.pf.fallas.clear()
        self.reloj.avanzar(6)
        self.ej.tick()                                                    # vuelve la red: se restablece
        self.assertEqual(self.viva()["estado"], "PROTEGIDA")

    def test_proteccion_que_desaparece_despues_se_restablece_sin_esperar(self):
        self.abrir()
        self.reloj.avanzar(300)
        self.pf.cancelar_salida("stop_loss", "user")
        self.entregar()
        self.assertEqual(self.viva()["estado"], "PROTEGIDA")
        self.assertEqual(len(self.pf.enviadas("PUT", "/v1/positions/")), 1)
        self.assertIn("EJ_SALIDA_NATIVA", self.tipos())
        self.assertTrue(self.ej.estado()["cobertura"]["completa"])

    def test_una_vista_vieja_no_es_un_incidente(self):
        """Si faltan eventos pero la plataforma sí tiene las salidas, no se declara incidente."""
        self.montar()
        self.entrar()                                                     # sin flujo: no llegan los eventos
        self.assertEqual(self.viva()["estado"], "ACEPTADA")
        self.reloj.avanzar(50)
        self.ej.tick()                                                    # consulta la orden por su id
        self.reloj.avanzar(20)
        self.ej.tick()
        self.assertEqual(self.viva()["estado"], "PROTEGIDA")
        self.assertEqual(self.libro.bloqueos(), {})
        self.assertNotIn("EJ_EMERGENCIA", self.tipos())

    def test_posicion_sin_proteccion_en_solo_lectura_no_escribe(self):
        self.montar(LIVE_READ_ONLY)
        self.pf.posicion_externa("binance|BTCUSDT", "long", "0.01")
        self.ej.conciliar("prueba", critico=True)
        self.assertIn("ACTIVIDAD_EXTERNA", self.libro.bloqueos())
        self.assertEqual(self.pf.escrituras(), [])


class CancelacionConcurrente(Caso):
    def test_cancelar_una_entrada_que_igual_se_ejecuta(self):
        self.montar()
        self.pf.llenado_inmediato = False
        self.entrar()
        self.assertEqual(self.viva()["estado"], "ACEPTADA")
        self.pf.carrera_cancelacion = True
        self.ej.pausar_entradas()
        borrados = self.pf.enviadas("DELETE", "/v1/orders/")
        self.assertEqual(len(borrados), 1)
        i = self.viva()
        self.assertEqual(i["estado"], "PROTEGIDA")                        # hubo fill: hay posición y se gestiona
        self.assertEqual(len([p for p in self.pf.posiciones.values() if p["status"] == "open"]), 1)
        self.assertNotIn("EJ_CIERRE", self.tipos())                       # cancelar no es cerrar
        self.assertEqual(self.pf.enviadas("POST", "/v1/positions/"), [])
        self.assertTrue(self.ej.estado()["cobertura"]["completa"])
        self.assertIn("PAUSA_OPERADOR", self.libro.bloqueos())
        self.assertEqual(len(self.entradas_enviadas()), 1)

    def test_cancelar_una_entrada_pendiente_sin_fill(self):
        self.montar()
        self.pf.llenado_inmediato = False
        self.entrar()
        self.ej.pausar_entradas()
        self.assertIsNone(self.viva())
        self.assertEqual(self.libro.ultima_intencion()["estado"], "SIN_EFECTO")
        self.assertEqual(self.pf.posiciones, {})
        self.assertEqual(next(iter(self.pf.ordenes.values()))["status"], "canceled")

    def test_cierre_que_coincide_con_el_objetivo_nativo(self):
        self.montar()
        self.conectar()
        self.entrar()
        self.entregar()
        self.pf.disparar("take_profit")                                   # la plataforma ya cerró por objetivo
        self.assertTrue(self.ej.cerrar_por_modelo())                      # y Codex pide cerrar al mismo tiempo
        self.entregar()
        cierres = self.de_tipo("EJ_CIERRE")
        self.assertEqual([c["estado"] for c in cierres], ["CONFIRMADO"])
        self.assertEqual(cierres[0]["motivo"], "OBJETIVO")                # el motivo real, no el pedido
        self.assertEqual([p["status"] for p in self.pf.posiciones.values()], ["closed"])
        self.assertEqual(len(self.entradas_enviadas()), 1)                # sin posición inversa
        self.assertNotIn("CIERRE_SIN_CONFIRMAR", self.libro.bloqueos())
        self.assertEqual(self.libro.incidentes(), [])

    def test_cierre_no_se_afirma_mientras_haya_posicion(self):
        self.montar()
        self.conectar()
        self.entrar()
        self.entregar()
        for _ in range(3):
            self.pf.fallar("POST", "/v1/positions/", "http", estado=503)
        self.assertFalse(self.ej.cerrar_por_modelo())
        self.assertEqual(self.viva()["estado"], "CERRANDO")
        self.assertEqual([c["estado"] for c in self.de_tipo("EJ_CIERRE")], ["SIN_CONFIRMAR"])
        self.assertIn("Cierre sin confirmar", self.de_tipo("EJ_CIERRE")[0]["aviso"])
        self.assertEqual([x["clase"] for x in self.libro.incidentes()], ["CIERRE_SIN_CONFIRMAR"])
        claves = {s["idem"] for s in self.pf.enviadas("POST", "/v1/positions/")}
        self.assertEqual(len(claves), 1)                                  # reintentos con la misma clave
        salidas = [o for o in self.pf.ordenes.values() if o.get("bracket_role")]
        self.assertTrue(all(o["status"] == "resting" for o in salidas))   # las protecciones siguen puestas
        self.assertEqual(self.pf.enviadas("DELETE"), [])

    def test_cierre_externo_manual_se_registra_como_tal(self):
        self.montar()
        self.conectar()
        self.entrar()
        self.entregar()
        posicion = next(iter(self.pf.posiciones.values()))
        orden = self.pf._orden(self.pf._mercado(posicion["market_id"]), side="sell", size=posicion["size"],
                               reduce_only=True, target_position_id=posicion["id"])
        self.pf._cerrar_posicion(posicion, orden, D("100000"), "user")    # alguien cerró en la web
        self.entregar()
        cierre = self.de_tipo("EJ_CIERRE")[-1]
        self.assertEqual((cierre["estado"], cierre["motivo"]), ("CONFIRMADO", "CIERRE_MANUAL_EXTERNO"))
        self.assertTrue(self.libro.bloqueos()["ACTIVIDAD_EXTERNA"]["persistente"])
        self.assertIn("EJ_AJENO", self.tipos())

    def test_posicion_agrandada_a_mano_no_se_adopta(self):
        self.montar()
        self.conectar()
        self.entrar()
        self.entregar()
        i = self.viva()
        posicion = self.pf.posiciones[i["position_id"]]
        posicion["size"] += D("0.01")
        self.pf._frame("position", "changed", position=dict(posicion))
        self.entregar()
        self.assertIn("ACTIVIDAD_EXTERNA", self.libro.bloqueos())
        self.ej.cerrar_y_bloquear("sandbox", CUENTA)
        cierre = self.pf.enviadas("POST", "/v1/positions/")[0]["cuerpo"]
        self.assertEqual(cierre["size"], D(i["llenado"]))                 # solo lo que abrió el ejecutor
        self.assertEqual(posicion["size"], D("0.01"))                     # el excedente ajeno queda


class ControlesDelOperador(Caso):
    def con_posicion(self):
        self.montar()
        self.conectar()
        self.entrar()
        self.entregar()
        self.assertEqual(self.viva()["estado"], "PROTEGIDA")

    def test_pausar_mantiene_posicion_vigilancia_y_protecciones(self):
        self.con_posicion()
        self.ej.pausar_entradas()
        self.assertEqual(self.pf.enviadas("DELETE"), [])
        self.assertEqual(self.pf.enviadas("POST", "/v1/positions/"), [])
        self.assertEqual(self.viva()["estado"], "PROTEGIDA")
        self.assertTrue(self.ej.estado()["cobertura"]["completa"])
        self.pf.disparar("take_profit")
        self.entregar()                                                   # la vigilancia sigue procesando
        self.assertEqual(self.de_tipo("EJ_CIERRE")[-1]["estado"], "CONFIRMADO")
        self.reloj.avanzar(120)
        self.assertEqual(self.entrar(mercado="NAS100")["estado"], "VETADA")
        self.reiniciar()
        self.assertTrue(self.libro.bloqueos()["PAUSA_OPERADOR"]["persistente"])
        self.assertEqual(self.entrar(mercado="NAS100")["estado"], "VETADA")
        self.assertEqual(len(self.entradas_enviadas()), 1)
        self.assertEqual(self.ej.levantar(["PAUSA_OPERADOR"]), ["PAUSA_OPERADOR"])
        self.reloj.avanzar(120)
        self.assertEqual(self.entrar(mercado="NAS100")["estado"], "ACEPTADA")

    def test_cerrar_y_bloquear_exige_entorno_y_cuenta(self):
        self.con_posicion()
        antes = len(self.pf.escrituras())
        self.assertRaises(EscrituraBloqueada, self.ej.cerrar_y_bloquear, "live", CUENTA)
        self.assertRaises(EscrituraBloqueada, self.ej.cerrar_y_bloquear, "sandbox", "otra-cuenta")
        self.assertEqual(len(self.pf.escrituras()), antes)
        self.assertNotIn("CIERRE_Y_BLOQUEO", self.libro.bloqueos())

    def test_cerrar_y_bloquear_cierra_sin_retirar_antes_los_stops(self):
        self.con_posicion()
        self.assertEqual(self.ej.cerrar_y_bloquear("sandbox", CUENTA), "CIERRE_CONFIRMADO")
        escrituras = [(s["metodo"], s["ruta"].rsplit("/", 1)[-1]) for s in self.pf.escrituras()]
        self.assertEqual(escrituras, [("POST", "orders"), ("POST", "close")])     # ni DELETE ni cancelación masiva
        self.assertFalse(any("cancel-all" in s["ruta"] or "close-all" in s["ruta"] or "reverse" in s["ruta"]
                             for s in self.pf.solicitudes))
        self.assertIsNone(self.viva())
        self.assertEqual([p["status"] for p in self.pf.posiciones.values()], ["closed"])
        self.assertEqual([o for o in self.pf.ordenes.values() if o["status"] in ("pending", "resting")], [])
        self.assertTrue(self.libro.bloqueos()["CIERRE_Y_BLOQUEO"]["persistente"])
        cierre = self.de_tipo("EJ_CIERRE")[-1]
        self.assertEqual((cierre["estado"], cierre["motivo"]), ("CONFIRMADO", "OPERADOR"))
        self.reloj.avanzar(120)
        self.assertEqual(self.entrar(mercado="NAS100")["estado"], "VETADA")

    def test_cerrar_y_bloquear_sin_confirmacion_deja_la_alerta(self):
        self.con_posicion()
        for _ in range(3):
            self.pf.fallar("POST", "/v1/positions/", "http", estado=503)
        self.assertEqual(self.ej.cerrar_y_bloquear("sandbox", CUENTA, intentos=2), "CIERRE_SIN_CONFIRMAR")
        self.assertEqual([x["clase"] for x in self.libro.incidentes()], ["CIERRE_SIN_CONFIRMAR"])
        self.assertEqual(len([p for p in self.pf.posiciones.values() if p["status"] == "open"]), 1)
        salidas = [o for o in self.pf.ordenes.values() if o.get("bracket_role")]
        self.assertTrue(all(o["status"] == "resting" for o in salidas))   # protecciones conservadas
        self.assertEqual(self.de_tipo("EJ_OPERADOR")[-1]["resultado"], "CIERRE_SIN_CONFIRMAR")
        self.assertIn("CIERRE_SIN_CONFIRMAR", self.ej.estado()["incidentes"])

    def test_cerrar_y_bloquear_con_entrada_pendiente_y_fill_en_transito(self):
        self.montar()
        self.pf.llenado_inmediato = False
        self.entrar()
        self.pf.carrera_cancelacion = True                                # el fill llega mientras se cancela
        self.assertEqual(self.ej.cerrar_y_bloquear("sandbox", CUENTA), "CIERRE_CONFIRMADO")
        metodos = [(s["metodo"], s["ruta"].rsplit("/", 1)[-1]) for s in self.pf.escrituras()]
        self.assertEqual(metodos[0], ("POST", "orders"))
        self.assertEqual(metodos[1][0], "DELETE")
        self.assertEqual(metodos[2], ("POST", "close"))
        self.assertEqual([p["status"] for p in self.pf.posiciones.values()], ["closed"])
        self.assertIsNone(self.viva())

    def test_cerrar_y_bloquear_no_toca_posiciones_ajenas(self):
        self.con_posicion()
        ajena = self.pf.posicion_externa("binance|ETHUSDT")
        self.entregar()
        self.ej.cerrar_y_bloquear("sandbox", CUENTA)
        cierres = self.pf.enviadas("POST", "/v1/positions/")
        self.assertEqual(len(cierres), 1)
        self.assertNotIn(ajena["id"], cierres[0]["ruta"])
        self.assertEqual(ajena["status"], "open")
        self.assertIn("ACTIVIDAD_EXTERNA", self.libro.bloqueos())

    def test_sin_exposicion_cerrar_y_bloquear_solo_bloquea(self):
        self.montar()
        self.assertEqual(self.ej.cerrar_y_bloquear("sandbox", CUENTA), "CIERRE_CONFIRMADO")
        self.assertEqual(self.pf.escrituras(), [])
        self.assertIn("CIERRE_Y_BLOQUEO", self.libro.bloqueos())

    def test_mandos_desde_otra_consola(self):
        self.con_posicion()
        self.libro.pedir_mando("PAUSAR_ENTRADAS")
        mando = self.libro.pedir_mando("CERRAR_Y_BLOQUEAR", f"sandbox|{CUENTA}")
        malo = self.libro.pedir_mando("CERRAR_Y_BLOQUEAR", "live|otra")
        self.ej.tick()
        self.assertEqual(self.libro.mando(mando)["resultado"], "CIERRE_CONFIRMADO")
        self.assertIn("No ejecutado", self.libro.mando(malo)["resultado"])
        self.assertEqual(self.libro.mandos_pendientes(), [])
        self.assertEqual(set(self.libro.bloqueos()), {"PAUSA_OPERADOR", "CIERRE_Y_BLOQUEO"})
        self.libro.pedir_mando("REANUDAR", "PAUSA_OPERADOR,CIERRE_Y_BLOQUEO")
        self.ej.tick()
        self.assertEqual(self.libro.bloqueos(), {})

    def test_orden_propia_residual_se_cancela_sola_y_no_es_actividad_externa(self):
        self.con_posicion()
        ultima = self.viva()
        posicion = self.pf.posiciones[ultima["position_id"]]
        orden = self.pf._orden(self.pf._mercado(posicion["market_id"]), side="sell", size=posicion["size"],
                               reduce_only=True, target_position_id=posicion["id"])
        # La plataforma cierra la posición y, por una falla suya, deja viva la salida de objetivo.
        sobrante = self.pf.ordenes[ultima["tp_order_id"]]
        self.pf._cerrar_posicion(posicion, orden, posicion["entry_price"], "system")
        sobrante.update(status="resting", cancel_reason=None)
        self.pf.drenar()
        self.ej.conciliar("prueba", critico=True)
        self.assertEqual(self.libro.ultima_intencion()["estado"], "CERRANDO")     # hay una orden propia residual
        self.assertEqual([s["ruta"] for s in self.pf.enviadas("DELETE")], [f"/v1/orders/{sobrante['id']}"])
        self.reloj.avanzar(4)
        self.ej.tick()
        self.assertIsNone(self.viva())
        self.assertNotIn("ACTIVIDAD_EXTERNA", {c for c, b in self.libro.bloqueos().items()
                                               if "orden" in (b["detalle"] or "")})
        self.assertEqual(self.pf.ordenes[sobrante["id"]]["status"], "canceled")
        self.assertFalse(any("cancel-all" in s["ruta"] for s in self.pf.solicitudes))

    def test_un_incidente_no_se_levanta_con_exposicion_viva(self):
        self.montar()
        self.conectar()
        self.pf.sin_salidas = True
        self.entrar()
        self.entregar()
        self.reloj.avanzar(9)
        self.ej.tick()
        self.assertEqual(self.ej.levantar(["INCIDENTE_PROTECCION", "NO_EXISTE"]), [])
        self.assertIn("INCIDENTE_PROTECCION", self.libro.bloqueos())


if __name__ == "__main__":
    unittest.main()
