"""Doble de la API pública documentada de MyFundedPerps. Solo para pruebas, sin red.

Implementa el transporte que usa el cliente y guarda cada solicitud que sale
del adaptador, para poder afirmar qué se envió y qué no. Reproduce el contrato
leído en la documentación (órdenes con SL/TP adjuntos, idempotencia, búsqueda
por client_order_id, posiciones, fills, política y flujo de cuenta) y permite
inyectar fallas: respuesta perdida, corte antes de enviar, fill parcial, salidas
ausentes, stop rechazado, límites, redirecciones y respuestas incompletas.

Nada de lo que produce este doble cuenta como evidencia de Sandbox o de Live.
"""
from collections import deque
from decimal import Decimal as D
import itertools
from urllib.parse import parse_qs, unquote, urlsplit

from ejecucion.errores import ErrorIncierto, ErrorSinEnvio
from ejecucion.formato import canonico, huella, leer_json
from ejecucion.transporte import Respuesta

# Claves ficticias e identificables: las pruebas buscan estas cadenas en diarios y errores.
CLAVE_TEST = "fp_test_FICTICIA_SOLO_PRUEBAS_0001"
CLAVE_LIVE = "fp_live_FICTICIA_SOLO_PRUEBAS_0002"
CLAVE_LIVE_LECTURA = "fp_live_FICTICIA_SOLO_LECTURA_0003"
ANFITRIONES = {"test": "sandbox.myfundedperpetuals.com", "live": "developers.myfundedperpetuals.com"}
COMISION = D("0.0003")


class Reloj:
    def __init__(self, t=1_800_000_000.0):
        self.t = float(t)

    def __call__(self):
        return self.t

    def avanzar(self, segundos):
        self.t += float(segundos)


def mercado(market_id, proveedor, coin, tick, decimales, minimo, apalancamiento, categoria):
    return {"market_id": market_id, "provider": proveedor, "symbol": coin, "coin": coin,
            "size_decimals": decimales, "max_leverage": apalancamiento, "tick_size": D(tick),
            "size_step": D(1).scaleb(-decimales), "min_size": D(minimo), "min_notional": 10,
            "default_venue": proveedor, "contract_size": 1, "category": categoria, "trading_enabled": True,
            "reduce_only": False}


class PlataformaFalsa:
    def __init__(self, entorno="test", reloj=None, cuenta="cta-prueba-0001", saldo="100000", inicial=None,
                 meta=None, piso=None, clave=None):
        self.entorno, self.reloj = entorno, reloj or Reloj()
        self.host = ANFITRIONES[entorno]
        self.claves = {clave or (CLAVE_TEST if entorno == "test" else CLAVE_LIVE)}
        self.id_cuenta = cuenta
        saldo = D(saldo)
        inicial = D(inicial) if inicial is not None else saldo
        self.cuenta = {"id": cuenta, "account_number": "100200300", "name": "Cuenta de prueba",
                       "display_name": "Cuenta de prueba", "stage": "evaluation", "status": "active",
                       "starting_balance": inicial, "balance": saldo, "created_at": 1_799_000_000_000,
                       "costs": None, "payouts_received": None}
        self.otras_cuentas = []
        self.meta = D(meta) if meta is not None else inicial * D("1.08")
        self.piso = D(piso) if piso is not None else inicial * D("0.94")
        self.piso_diario = None
        self.politica = {
            "account_id": cuenta, "observed_at": 0, "advisory": True, "status": "active", "stage": "evaluation",
            "manual_trading_blocked": False, "opening_exposure_restricted": False, "payout_pending": False,
            "copy_follower_locked": False, "copy_scope_blocked": False, "fee_exempt": False,
            "restriction": None, "copy_stop": None, "competition": None,
            "trading_halt": {"platform": False, "categories": []},
            "limits": {"trades_per_minute": 30, "trades_per_hour": 250, "trades_per_day": 0,
                       "order_cooldown_ms": 500, "max_open_positions": 15, "max_position_value_usd": 500000,
                       "min_order_notional_usd": 10, "max_book_staleness_ms": 5000,
                       "maintenance_margin_ratio_bps": 50, "liquidation_fee_bps": 10, "max_resting_orders": 20,
                       "risk_touch_window_ms": 0},
            "unlimited_trade_count_threshold": 0,
            "slippage_tolerance_bps": {"min": 1, "max": 250, "market_order_maximum_by_provider": {
                "binance": 50, "composite": 50, "hyperliquid": 50}},
            "account_rules": [], "maximum_total_notional_usd": None}
        self.copias = []
        self.mercados = [
            mercado("binance|BTCUSDT", "binance", "BTCUSDT", "0.1", 5, "0.00010", 10, "crypto"),
            mercado("binance|ETHUSDT", "binance", "ETHUSDT", "0.01", 4, "0.0010", 10, "crypto"),
            mercado("composite|XYZ100", "composite", "XYZ100", "0.01", 3, "0.001", 40, "indices"),
            mercado("hyperliquid|xyz:SP500", "hyperliquid", "xyz:SP500", "0.01", 3, "0.001", 40, "indices"),
        ]
        self.precios = {"binance|BTCUSDT": (D("99990"), D("100010")), "binance|ETHUSDT": (D("3999.5"), D("4000.5")),
                        "composite|XYZ100": (D("19999"), D("20001")), "hyperliquid|xyz:SP500": (D("5999.5"), D("6000.5"))}
        self.ordenes, self.posiciones, self.ejecuciones = {}, {}, []
        self.idempotencia = {}
        self.solicitudes = []
        self.fallas = deque()
        self._n = itertools.count(1)
        # comportamiento programable
        self.llenado_inmediato = True
        self.fraccion_llenado = None
        self.sin_salidas = False
        self.rechazar_stop = False
        self.rechazar_restablecer = False
        self.carrera_cancelacion = False
        # flujo de cuenta
        self.frames = deque()
        self.seq = 0
        self.stream_id = "flujo-1"
        self.sin_eventos = False

    # ── registro de solicitudes ──────────────────────────────────────────────────────────
    def enviadas(self, metodo=None, prefijo=None):
        return [s for s in self.solicitudes
                if (metodo is None or s["metodo"] == metodo) and (prefijo is None or s["ruta"].startswith(prefijo))]

    def escrituras(self):
        return [s for s in self.solicitudes if s["metodo"] != "GET"]

    def fallar(self, metodo, prefijo, accion, **datos):
        """Programa una falla para la próxima solicitud que coincida."""
        self.fallas.append(dict(metodo=metodo, prefijo=prefijo, accion=accion, **datos))

    # ── utilidades ───────────────────────────────────────────────────────────────────────
    def _id(self, prefijo):
        return f"{prefijo}-{next(self._n):04d}"

    def _ms(self):
        return int(self.reloj() * 1000)

    def _ok(self, data, estado=200, **extra):
        return Respuesta(estado, {"x-request-id": "req-prueba"}, canonico({"data": data, **extra}).encode())

    def _error(self, estado, codigo, mensaje="Solicitud rechazada", cabeceras=None, **extra):
        cuerpo = {"error": {"code": codigo, "message": mensaje, "request_id": "req-prueba", **extra}}
        return Respuesta(estado, {"x-request-id": "req-prueba", **(cabeceras or {})}, canonico(cuerpo).encode())

    def medio(self, market_id):
        bid, ask = self.precios[market_id]
        return (bid + ask) / 2

    def fijar_precio(self, market_id, medio, ancho="20"):
        self.precios[market_id] = (D(medio) - D(ancho) / 2, D(medio) + D(ancho) / 2)

    def _riesgo(self):
        saldo = self.cuenta["balance"]
        flotante = sum((self._signo(p) * p["size"] * (self.medio(p["market_id"]) - p["entry_price"])
                        for p in self.posiciones.values() if p["status"] == "open"), D(0))
        margen = sum((p["size"] * p["entry_price"] / p["leverage"] for p in self.posiciones.values()
                      if p["status"] == "open"), D(0))
        equity = saldo + flotante
        return {"observed_at": self._ms(), "marks_complete": True, "missing_markets": [], "equity": equity,
                "unrealized_pnl": flotante, "margin_used": margen, "available_balance": max(D(0), saldo - margen),
                "gross_exposure": margen, "daily_loss_floor": self.piso_diario, "max_drawdown_floor": self.piso,
                "daily_loss_room": None, "max_drawdown_room": equity - self.piso,
                "remaining_profit": self.meta - saldo, "remaining_profit_equity": self.meta - equity,
                "requirements": {"daily_loss_pct": None, "max_drawdown_pct": 5, "profit_target_pct": 5,
                                 "consistency_pct": None, "minimum_trading_days": None}}

    @staticmethod
    def _signo(posicion):
        return 1 if posicion["side"] == "long" else -1

    # ── flujo de cuenta ──────────────────────────────────────────────────────────────────
    def _cuenta_de_flujo(self):
        riesgo = self._riesgo()
        return {**{k: v for k, v in self.cuenta.items() if k not in ("costs", "payouts_received")},
                "locked_out": False, "trader_lockout": None, "margin_used": riesgo["margin_used"],
                "available_balance": riesgo["available_balance"],
                "risk_limits": {"daily_loss_floor": self.piso_diario, "max_drawdown_floor": self.piso,
                                "remaining_profit": self.meta - self.cuenta["balance"],
                                "requirements": {"daily_loss_pct": None, "max_drawdown_pct": 5,
                                                 "profit_target_pct": 5}},
                "trading_policy": {"limits": {k: v for k, v in self.politica["limits"].items()},
                                   "maximum_total_notional_usd": None,
                                   "trading_halt": dict(self.politica["trading_halt"])}}

    def _frame(self, tipo, evento=None, **carga):
        if self.sin_eventos:
            return None
        self.seq += 1
        frame = {"type": tipo, "seq": self.seq, "time": self._ms(), "account_id": self.id_cuenta, **carga}
        if evento:
            frame["event"] = evento
        self.frames.append(frame)
        return frame

    def saludo(self, reanudado=False, nuevo_flujo=False):
        """hello y, si el flujo es nuevo, snapshot y snapshot_end, como al conectar."""
        if nuevo_flujo:
            self.stream_id = self._id("flujo")
            self.seq = 0
        self.frames.append({"type": "hello", "stream_id": self.stream_id, "environment": self.entorno,
                            "resumed": reanudado, "server_time": self._ms(), "heartbeat_interval_ms": 15000})
        if not reanudado:
            self.instantanea()
            self.seq += 1
            self.frames.append({"type": "snapshot_end", "seq": self.seq, "time": self._ms(), "accounts": 1})

    def instantanea(self, razon=None):
        ultimo = self.ejecuciones[-1] if self.ejecuciones else None
        self.seq += 1
        frame = {"type": "snapshot", "seq": self.seq, "account_id": self.id_cuenta,
                 "account": self._cuenta_de_flujo(),
                 "orders": [dict(o) for o in self.ordenes.values() if o["status"] in ("pending", "resting")],
                 "positions": [dict(p) for p in self.posiciones.values() if p["status"] == "open"],
                 "latest_fill": {"id": ultimo["id"], "settled_at": ultimo["settled_at"]} if ultimo else None}
        if razon:
            frame["reason"] = razon
        self.frames.append(frame)

    def latido(self, conectado=True):
        self.frames.append({"type": "heartbeat", "time": self._ms(), "upstream_connected": conectado})

    def drenar(self):
        frames = list(self.frames)
        self.frames.clear()
        return frames

    # ── motor de órdenes ─────────────────────────────────────────────────────────────────
    def _orden(self, m, **campos):
        orden = {"id": self._id("ord"), "account_id": self.id_cuenta, "market_id": m["market_id"],
                 "provider": m["provider"], "symbol": m["symbol"], "coin": m["coin"], "type": "market",
                 "mode": "market", "side": "buy", "size": D(0), "expected_price": self.medio(m["market_id"]),
                 "leverage": D(1), "margin_mode": "isolated", "reduce_only": False, "status": "pending",
                 "requested_at": self._ms()}
        orden.update(campos)
        self.ordenes[orden["id"]] = orden
        return orden

    def _mercado(self, market_id):
        return next((m for m in self.mercados if m["market_id"] == market_id), None)

    def _posicion_de(self, market_id):
        return next((p for p in self.posiciones.values() if p["market_id"] == market_id and p["status"] == "open"), None)

    def _ejecutar(self, orden, cantidad, precio, pnl=D(0), ident=None):
        """Anota una ejecución. En `GET /v1/fills` cada elemento es una orden cuyo id es el del fill."""
        comision = cantidad * precio * COMISION
        self.cuenta["balance"] += pnl - comision
        posicion = self._posicion_de(orden["market_id"])
        despues = posicion["size"] if posicion else D(0)
        item = {**orden, "id": ident or orden["id"], "status": "filled", "size": cantidad, "fill_price": precio,
                "notional": cantidad * precio, "fee": comision, "realized_pnl": pnl, "settled_at": self._ms(),
                "position_side_after": posicion["side"] if posicion else "flat", "position_size_after": despues}
        if ident:
            item["partial_fill_root_order_id"] = orden["id"]
        self.ejecuciones.append(item)
        self._frame("fill", fill={
            "id": item["id"], "order_id": orden["id"], "account_id": self.id_cuenta,
            "market_id": orden["market_id"], "provider": orden["provider"], "symbol": orden["symbol"],
            "coin": orden["coin"], "side": orden["side"], "order_type": orden["type"], "size": cantidad,
            "reduce_only": orden["reduce_only"], "client_order_id": orden.get("client_order_id"), "price": precio,
            "notional": cantidad * precio, "fee": comision, "realized_pnl": pnl,
            "position_side_after": item["position_side_after"], "position_size_after": despues,
            "time": self._ms()})
        return item

    def _salida(self, posicion, entrada, rol, precio, cantidad, rechazada=False):
        m = self._mercado(posicion["market_id"])
        orden = self._orden(m, type="stop_market" if rol == "stop_loss" else "take_market",
                            mode="stop_market" if rol == "stop_loss" else "take_market",
                            side="sell" if posicion["side"] == "long" else "buy", size=cantidad,
                            reduce_only=True, status="rejected" if rechazada else "resting",
                            trigger_price=precio, bracket_role=rol, target_position_id=posicion["id"],
                            parent_order_id=entrada["id"] if entrada else None)
        if rechazada:
            orden["reject_reason"] = "rule_violation"
        self._frame("order", "rejected" if rechazada else "created", order=dict(orden))
        return orden

    def llenar(self, order_id, fraccion=None):
        """Ejecuta una entrada de mercado pendiente, total o parcialmente."""
        orden = self.ordenes[order_id]
        if orden["status"] != "pending":
            return None
        bid, ask = self.precios[orden["market_id"]]
        precio = ask if orden["side"] == "buy" else bid
        pedido = orden.get("initial_size", orden["size"])
        restante = pedido - orden.get("filled_size", D(0))
        cantidad = restante if fraccion is None else (pedido * D(fraccion)).quantize(self._mercado(
            orden["market_id"])["size_step"])
        cantidad = min(cantidad, restante)
        parcial = cantidad < restante or orden.get("filled_size", D(0)) > 0
        posicion = self._posicion_de(orden["market_id"])
        if posicion is None:
            posicion = {"id": self._id("pos"), "account_id": self.id_cuenta, "market_id": orden["market_id"],
                        "provider": orden["provider"], "symbol": orden["symbol"], "coin": orden["coin"],
                        "side": "long" if orden["side"] == "buy" else "short", "size": cantidad,
                        "entry_price": precio, "leverage": orden["leverage"], "margin_mode": orden["margin_mode"],
                        "isolated_margin_extra": 0, "status": "open", "opened_at": self._ms()}
            self.posiciones[posicion["id"]] = posicion
            nueva = True
        else:
            posicion["size"] += cantidad
            nueva = False
        orden["initial_size"] = pedido
        orden["filled_size"] = orden.get("filled_size", D(0)) + cantidad
        completa = orden["filled_size"] >= pedido
        self._ejecutar(orden, cantidad, precio, ident=self._id("eje") if parcial else None)
        if completa:
            orden.update(status="filled", fill_price=precio, settled_at=self._ms(),
                         size=cantidad if not parcial else orden["size"])
        self._frame("order", "filled" if completa else "partially_filled", order=dict(orden))
        self._frame("position", "opened" if nueva else "changed", position=dict(posicion))
        if not self.sin_salidas:
            previas = [o for o in self.ordenes.values() if o.get("parent_order_id") == orden["id"]
                       and o["status"] == "resting"]
            if previas:
                for salida in previas:      # las salidas crecen para cubrir el nuevo tamaño
                    salida["size"] = posicion["size"]
                    self._frame("order", "edited", order=dict(salida))
            else:
                sl = self._salida(posicion, orden, "stop_loss", orden["attached_stop_loss_price"],
                                  posicion["size"], rechazada=self.rechazar_stop)
                tp = self._salida(posicion, orden, "take_profit", orden["attached_take_profit_price"],
                                  posicion["size"])
                sl["oco_sibling_order_id"], tp["oco_sibling_order_id"] = tp["id"], sl["id"]
                orden.update(stop_loss_order_id=sl["id"], take_profit_order_id=tp["id"])
                self._frame("order", "edited", order=dict(orden))
        self._frame("account", "updated", changes=["balance"], account=self._cuenta_de_flujo())
        return posicion

    def avanzar(self):
        """Ejecuta las entradas de mercado que siguen pendientes."""
        for orden in [o for o in self.ordenes.values() if o["status"] == "pending" and not o["reduce_only"]]:
            self.llenar(orden["id"], self.fraccion_llenado)

    def _cerrar_posicion(self, posicion, orden, precio, razon, cantidad=None):
        cantidad = min(cantidad or posicion["size"], posicion["size"])
        pnl = self._signo(posicion) * cantidad * (precio - posicion["entry_price"])
        posicion["size"] -= cantidad
        plano = posicion["size"] <= 0
        if plano:
            posicion.update(status="closed", closed_at=self._ms(), exit_price=precio, close_reason=razon,
                            realized_pnl=pnl)
        self._ejecutar(orden, cantidad, precio, pnl=pnl)
        orden.update(status="filled", fill_price=precio, settled_at=self._ms())
        self._frame("order", "filled", order=dict(orden))
        for otra in self.ordenes.values():
            if (otra["id"] != orden["id"] and otra.get("target_position_id") == posicion["id"]
                    and otra["status"] in ("resting", "pending")):
                if plano:
                    otra.update(status="canceled", canceled_at=self._ms(),
                                cancel_reason="oco" if orden.get("bracket_role") else "reduce_only")
                    self._frame("order", "canceled", order=dict(otra))
                else:
                    otra["size"] = posicion["size"]
                    self._frame("order", "edited", order=dict(otra))
        self._frame("position", "closed" if plano else "changed", position=dict(posicion))
        self._frame("account", "updated", changes=["balance"], account=self._cuenta_de_flujo())

    def disparar(self, rol, market_id=None, precio=None):
        """Ejecuta el stop o el objetivo nativo de la posición abierta."""
        posicion = next(p for p in self.posiciones.values()
                        if p["status"] == "open" and (market_id is None or p["market_id"] == market_id))
        salida = next(o for o in self.ordenes.values() if o.get("target_position_id") == posicion["id"]
                      and o.get("bracket_role") == rol and o["status"] == "resting")
        salida["stop_triggered_at"] = self._ms()
        self._frame("order", "triggered", order=dict(salida))
        self._cerrar_posicion(posicion, salida, D(precio) if precio else salida["trigger_price"], rol)
        return salida

    def cancelar_salida(self, rol, razon="user"):
        salida = next(o for o in self.ordenes.values() if o.get("bracket_role") == rol and o["status"] == "resting")
        salida.update(status="canceled", canceled_at=self._ms(), cancel_reason=razon)
        self._frame("order", "canceled", order=dict(salida))
        return salida

    def posicion_externa(self, market_id="binance|ETHUSDT", lado="long", cantidad="0.5"):
        m = self._mercado(market_id)
        posicion = {"id": self._id("pos"), "account_id": self.id_cuenta, "market_id": market_id,
                    "provider": m["provider"], "symbol": m["symbol"], "coin": m["coin"], "side": lado,
                    "size": D(cantidad), "entry_price": self.medio(market_id), "leverage": D(2),
                    "margin_mode": "cross", "isolated_margin_extra": 0, "status": "open", "opened_at": self._ms()}
        self.posiciones[posicion["id"]] = posicion
        self._frame("position", "opened", position=dict(posicion))
        return posicion

    def cambiar_nivel(self, meta, saldo=None, estado="active"):
        """La plataforma reinicia el saldo y cambia la meta conservando el mismo ID de cuenta."""
        self.meta = D(meta)
        self.cuenta["balance"] = D(saldo) if saldo is not None else self.cuenta["starting_balance"]
        self.cuenta["status"] = estado
        self._frame("account", "updated", changes=["balance", "status"], account=self._cuenta_de_flujo())

    # ── transporte ───────────────────────────────────────────────────────────────────────
    def enviar(self, metodo, host, ruta, cabeceras, cuerpo=None, timeout=15):
        partes = urlsplit(ruta)
        consulta = {k: v[0] for k, v in parse_qs(partes.query).items()}
        camino = partes.path
        contenido = leer_json(cuerpo) if cuerpo else None
        autorizacion = cabeceras.get("Authorization")
        registro = dict(metodo=metodo, host=host, ruta=camino, consulta=consulta, cuerpo=contenido,
                        texto=cuerpo.decode() if cuerpo else None, autenticada=autorizacion is not None,
                        idem=cabeceras.get("Idempotency-Key"), cabeceras=dict(cabeceras), t=self.reloj())
        self.solicitudes.append(registro)
        falla = next((f for f in self.fallas if f["metodo"] == metodo and camino.startswith(f["prefijo"])), None)
        if falla:
            self.fallas.remove(falla)
            if falla["accion"] == "caer":
                raise ErrorSinEnvio("Sin conexión (falla programada)")
            if falla["accion"] == "http":
                return self._error(falla["estado"], falla.get("codigo", "error"), cabeceras=falla.get("cabeceras"),
                                   **falla.get("extra", {}))
            if falla["accion"] == "redirigir":
                return Respuesta(302, {"location": "https://otro-host.example/v1/orders"}, b"")
            if falla["accion"] == "silencio":
                raise ErrorIncierto("Sin respuesta (falla programada, la solicitud no se procesó)")
        if host != self.host:
            return self._error(401, "invalid_api_key", f"Usá {self.host} para esta clave")
        publica = camino == "/v1" or (camino == "/v1/markets" and metodo == "GET")
        if not publica and (not autorizacion or autorizacion.removeprefix("Bearer ") not in self.claves):
            return self._error(401, "invalid_api_key", "Clave inválida")
        respuesta = self._atender(metodo, camino, consulta, contenido, registro)
        if falla and falla["accion"] == "perder":
            raise ErrorIncierto("Tiempo de espera agotado (la plataforma sí procesó la solicitud)")
        if falla and falla["accion"] == "parcial":
            return Respuesta(respuesta.estado, respuesta.cabeceras, respuesta.cuerpo[:max(1, len(respuesta.cuerpo) // 2)])
        return respuesta

    def _atender(self, metodo, camino, consulta, cuerpo, registro):
        tramos = [unquote(t) for t in camino.split("/") if t]
        if camino == "/v1":
            return self._ok({"name": "MyFundedPerps API (doble de prueba)", "version": "prueba",
                             "environment": self.entorno, "documentation": "https://docs.example/"})
        if metodo == "GET":
            if camino == "/v1/accounts":
                return self._ok([dict(self.cuenta), *self.otras_cuentas])
            if camino == f"/v1/accounts/{self.id_cuenta}":
                return self._ok({**self.cuenta, "risk": self._riesgo()})
            if camino == f"/v1/accounts/{self.id_cuenta}/trading-policy":
                return self._ok({**self.politica, "observed_at": self._ms()})
            if camino == "/v1/copy-trading":
                return self._ok(list(self.copias))
            if camino == "/v1/trader-lockout":
                return self._ok([{"account_id": self.id_cuenta, "name": self.cuenta["name"], "trader_lockout": None}])
            if camino == "/v1/economic-calendar":
                return self._ok({"generated_at": self._ms(), "truncated": False, "sources": [], "events": []})
            if camino == "/v1/markets":
                return self._ok([dict(m) for m in self.mercados])
            if len(tramos) == 4 and tramos[1] == "markets" and tramos[3] == "quote":
                return self._cotizar(tramos[2], consulta)
            if camino == "/v1/orders":
                if "client_order_id" in consulta:
                    return self._ok([dict(o) for o in self.ordenes.values()
                                     if o.get("client_order_id") == consulta["client_order_id"]], has_more=False)
                return self._ok([dict(o) for o in self.ordenes.values() if o["status"] in ("pending", "resting")],
                                has_more=False)
            if len(tramos) == 3 and tramos[1] == "orders":
                orden = self.ordenes.get(tramos[2])
                return self._ok(dict(orden)) if orden else self._error(404, "order_not_found")
            if camino == "/v1/positions":
                return self._ok([dict(p) for p in self.posiciones.values() if p["status"] == "open"])
            if len(tramos) == 3 and tramos[1] == "positions":
                posicion = self.posiciones.get(tramos[2])
                return self._ok(dict(posicion)) if posicion else self._error(404, "position_not_found")
            if camino == "/v1/fills":
                todas = list(reversed(self.ejecuciones))      # la más reciente primero
                inicio = int(consulta.get("cursor", "0"))
                limite = int(consulta.get("limit", "50"))
                pagina = todas[inicio:inicio + limite]
                hay_mas = inicio + limite < len(todas)
                extra = {"has_more": hay_mas}
                if hay_mas:
                    extra["next_cursor"] = str(inicio + limite)
                return self._ok([dict(e) for e in pagina], **extra)
            return self._error(404, "not_found")
        if metodo == "POST" and camino == "/v1/orders":
            return self._crear(cuerpo, registro)
        if metodo == "DELETE" and len(tramos) == 3 and tramos[1] == "orders":
            return self._cancelar(tramos[2])
        if metodo == "POST" and len(tramos) == 4 and tramos[1] == "positions" and tramos[3] == "close":
            return self._cerrar(tramos[2], cuerpo, registro)
        if metodo == "PUT" and len(tramos) == 4 and tramos[1] == "positions" and tramos[3] == "exit-orders":
            return self._salidas(tramos[2], cuerpo)
        return self._error(405, "method_not_allowed")

    def _cotizar(self, market_id, consulta):
        if market_id not in self.precios:
            return self._error(404, "market_not_found")
        bid, ask = self.precios[market_id]
        lado = consulta.get("side")
        toque = ask if lado == "buy" else bid
        cantidad = D(consulta.get("size", "0"))
        return self._ok({"status": "ok", "market_id": market_id, "provider": self._mercado(market_id)["provider"],
                         "symbol": self._mercado(market_id)["symbol"], "coin": self._mercado(market_id)["coin"],
                         "bid": bid, "ask": ask, "mid": (bid + ask) / 2, "time": self._ms(), "fillable": True,
                         "requested_side": lado, "requested_size": cantidad, "estimated_fill_price": toque,
                         "worst_price": toque, "estimated_notional": cantidad * toque, "fee_bps": 3,
                         "slippage_bps": 50})

    def _idempotente(self, registro, cuerpo):
        """(respuesta previa o None, clave). Misma clave y mismo cuerpo devuelven la orden actual."""
        clave = registro["idem"]
        if not clave:
            return self._error(400, "invalid_order", "Falta Idempotency-Key"), None
        firma = (registro["ruta"], huella(canonico(cuerpo)))
        previa = self.idempotencia.get(clave)
        if previa:
            if previa[0] != firma:
                return self._error(409, "idempotency_key_conflict", "La clave ya se usó con otro contenido"), None
            return self._ok(dict(self.ordenes[previa[1]]), 200), None
        return None, (clave, firma)

    def _crear(self, cuerpo, registro):
        previa, nueva = self._idempotente(registro, cuerpo)
        if previa:
            return previa
        m = self._mercado(cuerpo.get("market_id"))
        if cuerpo.get("account_id") != self.id_cuenta or m is None:
            return self._error(404, "account_not_found")
        cid = cuerpo.get("client_order_id")
        existente = next((o for o in self.ordenes.values() if cid and o.get("client_order_id") == cid), None)
        if existente:
            return self._error(409, "client_order_id_conflict")
        if self.politica["manual_trading_blocked"] or self.politica["copy_follower_locked"]:
            return self._error(422, "rule_violation", rule_id="manual-trading-blocked")
        if any(o["status"] == "pending" and o["market_id"] == m["market_id"] and o["type"] == "market"
               for o in self.ordenes.values()):
            return self._error(422, "order_pending")
        orden = self._orden(m, side=cuerpo["side"], size=D(str(cuerpo["size"])), client_order_id=cid,
                            expected_price=D(str(cuerpo.get("expected_price", self.medio(m["market_id"])))),
                            leverage=D(str(cuerpo["leverage"])), margin_mode=cuerpo["margin_mode"],
                            attached_take_profit_price=D(str(cuerpo["take_profit_price"])),
                            attached_stop_loss_price=D(str(cuerpo["stop_loss_price"])))
        self.idempotencia[nueva[0]] = (nueva[1], orden["id"])
        self._frame("order", "created", order=dict(orden))
        respuesta = self._ok(dict(orden), 201)       # la respuesta informa pending: aceptación no es ejecución
        if self.llenado_inmediato:
            self.llenar(orden["id"], self.fraccion_llenado)
        return respuesta

    def _cancelar(self, order_id):
        orden = self.ordenes.get(order_id)
        if orden is None:
            return self._error(404, "order_not_found")
        if orden["status"] not in ("pending", "resting"):
            return self._error(409, "order_not_cancelable", "La orden ya es terminal")
        if self.carrera_cancelacion and orden["status"] == "pending" and not orden["reduce_only"]:
            # La cancelación se acepta en cola y la orden termina ejecutada.
            self.llenar(order_id)
            return self._ok({"id": order_id, "canceled": True, "queued": True})
        orden.update(status="canceled", canceled_at=self._ms(), cancel_reason="user")
        self._frame("order", "canceled", order=dict(orden))
        return self._ok({"id": order_id, "canceled": True})

    def _cerrar(self, position_id, cuerpo, registro):
        previa, nueva = self._idempotente(registro, cuerpo)
        if previa:
            return previa
        posicion = self.posiciones.get(position_id)
        if posicion is None or posicion["status"] != "open":
            return self._error(422, "position_changed", "La posición ya no está abierta")
        bid, ask = self.precios[posicion["market_id"]]
        orden = self._orden(self._mercado(posicion["market_id"]),
                            side="sell" if posicion["side"] == "long" else "buy",
                            size=D(str(cuerpo["size"])) if cuerpo.get("size") else posicion["size"],
                            reduce_only=True, client_order_id=cuerpo.get("client_order_id"),
                            leverage=posicion["leverage"], margin_mode=posicion["margin_mode"],
                            target_position_id=position_id)
        self.idempotencia[nueva[0]] = (nueva[1], orden["id"])
        respuesta = self._ok(dict(orden), 201)
        self._cerrar_posicion(posicion, orden, bid if posicion["side"] == "long" else ask, "user", orden["size"])
        return respuesta

    def _salidas(self, position_id, cuerpo):
        posicion = self.posiciones.get(position_id)
        if posicion is None or posicion["status"] != "open":
            return self._error(404, "position_not_found")
        if self.rechazar_restablecer:
            return self._error(422, "rule_violation", rule_id="exit-allocation")
        if D(str(cuerpo["expected_position_size"])) != posicion["size"]:
            return self._error(409, "position_changed")
        for op in cuerpo["operations"]:
            if op["kind"] == "cancel":
                orden = self.ordenes[op["order_id"]]
                orden.update(status="canceled", canceled_at=self._ms(), cancel_reason="replaced")
                self._frame("order", "canceled", order=dict(orden))
            elif op["kind"] == "place":
                self._salida(posicion, None, "stop_loss" if op["group"] == "sl" else "take_profit",
                             D(str(op["price"])), D(str(op["size"])))
        return self._ok(dict(posicion))


class ConexionFalsa:
    """Conexión de flujo que entrega los frames encolados por la plataforma falsa."""

    def __init__(self, plataforma, reloj, paso=1.0):
        self.plataforma, self.reloj, self.paso = plataforma, reloj, paso
        self.cerrada = False
        self.codigo_de_cierre = None

    def recv(self, timeout=1):
        if self.cerrada:
            raise ConnectionError("conexión cerrada")       # como una conexión real después de close()
        if self.codigo_de_cierre is not None:
            error = ConnectionError("cierre programado")
            error.code = self.codigo_de_cierre
            raise error
        if self.plataforma.frames:
            return canonico(self.plataforma.frames.popleft())
        self.reloj.avanzar(self.paso)
        raise TimeoutError

    def close(self):
        self.cerrada = True
