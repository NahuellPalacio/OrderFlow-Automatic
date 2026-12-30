"""Ejecutor: de una propuesta de Codex a la confirmación del cierre por la plataforma.

Qué decide cada parte:
  · El modelo propone mercado, dirección y distancias, o se abstiene.
  · Este módulo, determinista, decide si se envía, cuánto y con qué protecciones.
  · La plataforma es el único origen válido de fills, posiciones y saldo.

Reglas que este archivo sostiene:
  · Una posición global. Con posición, entrada pendiente o respuesta incierta no
    se abre nada en ningún mercado. Sin piramidación, martingala ni reversión.
  · Solo entradas de mercado con tolerancia de deslizamiento y SL/TP nativos
    adjuntos desde la solicitud inicial.
  · La intención y sus identificadores se guardan antes de enviar. Una duda se
    resuelve buscando la orden existente, nunca con una orden nueva.
  · Aceptación no es ejecución; fill no es protección; cancelación no es cierre.
  · Exposición sin protección confirmada: se bloquean entradas y se intenta
    restablecer la protección o cerrar. Nunca se aumenta ni se invierte.
"""
from decimal import Decimal as D
import json
import threading
import time

from motor import INICIO, PISO, leer_fecha

from . import VERSION
from .errores import (DestinoNoPermitido, EntradaBloqueada, ErrorConflicto, ErrorEjecucion, ErrorIncierto,
                      ErrorLimite, ErrorRechazo, ErrorSinEnvio, EscrituraBloqueada, PresupuestoAgotado)
from .formato import dec, nuevo_id, utc, utc_ms
from .modos import LIVE, LIVE_READ_ONLY, SANDBOX
from .riesgo import (ControlRiesgo, NIVEL_OBJETIVO, Veto, cotizacion_de, dimensionar, meta_de, nivel_por_meta,
                     reglas_de)
from .secretos import enmascarar

FALLOS_RED = (ErrorIncierto, ErrorSinEnvio, ErrorRechazo, PresupuestoAgotado, DestinoNoPermitido)
# Bloqueos que se recalculan a partir del estado conciliado. Los demás son explícitos.
CALCULADOS = ("SIN_SINCRONIZAR", "CUENTA_INACTIVA", "NEGOCIACION_BLOQUEADA", "APERTURA_RESTRINGIDA",
              "SOLO_REDUCCION", "COPIA_ACTIVA", "PAGO_PENDIENTE", "PLATAFORMA_DETENIDA", "COMPETENCIA",
              "NIVEL_INCIERTO", "REGLAS_DISTINTAS", "INFORMACION_CRITICA", "FLUJO", "PAUSA_DIARIA",
              "VENCIMIENTO")
# Bloqueos que solo levanta el operador, con una acción explícita.
DEL_OPERADOR = ("PAUSA_OPERADOR", "CIERRE_Y_BLOQUEO", "INCIDENTE_PROTECCION", "TRANSICION_NIVEL",
                "ACTIVIDAD_EXTERNA", "CORTE_INTERNO", "META_ALCANZADA", "CREDENCIAL", "SIN_MODELO",
                "CIERRE_SIN_CONFIRMAR", "FILLS_INCOMPLETOS", "DESTINO")
ACTIVAS = ("pending", "resting")
FINALES_INTENCION = ("RECHAZADA", "SIN_EFECTO", "CERRADA")
ESPERA_SIN_EFECTO = 30          # segundos tras el vencimiento antes de dar por no ocurrida una entrada
MAX_PAGINAS_FILLS = 5
MINIMA = D("0.00000001")


def _plano(valor):
    if isinstance(valor, D):
        # Texto decimal exacto y sin ceros de relleno: 5000, 99500, 4998.9624.
        texto = format(valor, "f")
        if "." in texto:
            texto = texto.rstrip("0").rstrip(".")
        return texto or "0"
    if isinstance(valor, dict):
        return {k: _plano(v) for k, v in valor.items()}
    if isinstance(valor, (list, tuple, set)):
        return [_plano(v) for v in valor]
    return valor


class Ejecutor:
    def __init__(self, modo, cliente, libro, config, autorizacion, diario=None, reloj=time.time,
                 sesion=None, esperar=time.sleep):
        if modo not in (SANDBOX, LIVE_READ_ONLY, LIVE):
            raise ErrorEjecucion("El ejecutor externo no se usa en LOCAL")
        if cliente.cuenta != libro.cuenta or cliente.entorno.nombre != libro.entorno:
            raise ErrorEjecucion("El registro no corresponde a la cuenta y al entorno del cliente")
        self.modo, self.cliente, self.libro, self.config = modo, cliente, libro, config
        self.cfg, self.limites, self.aut = config.ejecucion, config.limites, autorizacion
        self._diario = diario or (lambda evento: None)
        self.reloj, self._esperar = reloj, esperar
        self.sesion = sesion or nuevo_id("ses")
        self.control = ControlRiesgo(libro, self.limites)
        self._candado = threading.RLock()
        self.cuenta = None              # último objeto Account conocido
        self.politica = None
        self.posiciones = {}            # abiertas, por id
        self.ordenes = {}               # de trabajo, por id
        self.ultima_sync = None
        self.flujo_ok = None            # None: sin flujo; True: al día; False: hueco, silencio o replay incompleto
        self.flujo_causa = ""
        self.eq_estimada = None
        self._riesgo_t = None
        self._politica_t = None
        self._copia = None              # True, False o None si no se pudo comprobar
        self._catalogo = None
        self._reglas_id = {}
        self._nivel_plataforma = None
        self._meta_plataforma = None
        self._reglas_distintas = []
        self._agenda = {}
        self._en_emergencia = False
        self._tamano_leido = None
        self._fill_total_avisado = set()
        self._ultimo_estado = None
        self._estado_t = 0

    # ── utilidades ───────────────────────────────────────────────────────────────────────
    def _emitir(self, tipo, **campos):
        evento = {"tipo": tipo, "utc": utc(self.reloj()), "v": 1, "modo": self.modo,
                  "cuenta": enmascarar(self.libro.cuenta)}
        evento.update({k: _plano(v) for k, v in campos.items() if v is not None})
        self.libro.anotar(evento)
        try:
            self._diario(evento)
        except Exception:               # el diario es observabilidad: nunca detiene la vigilancia
            pass
        return evento

    def _bloquear(self, causa, detalle="", persistente=False):
        if self.libro.bloquear(causa, detalle, persistente):
            self._emitir("EJ_BLOQUEO", causa=causa, detalle=detalle, persistente=persistente)
            return True
        return False

    def _desbloquear(self, causa):
        if self.libro.desbloquear(causa):
            self._emitir("EJ_DESBLOQUEO", causa=causa)
            return True
        return False

    def _toca(self, nombre, espera):
        ahora = self.reloj()
        if ahora < self._agenda.get(nombre, 0):
            return False
        self._agenda[nombre] = ahora + espera
        return True

    def _saldo(self):
        return dec((self.cuenta or {}).get("balance"))

    def _fusionar_cuenta(self, nueva, de_flujo=False):
        """Guarda el último objeto de cuenta. El flujo no trae equity: solo saldo y límites."""
        previa = self.cuenta or {}
        fusion = {**previa, **nueva}
        if de_flujo and isinstance(nueva.get("risk_limits"), dict) and isinstance(previa.get("risk"), dict):
            # Los campos que comparten ambas formas se toman siempre del dato más nuevo.
            fusion["risk"] = {**previa["risk"], **{k: nueva["risk_limits"][k] for k in (
                "remaining_profit", "max_drawdown_floor", "daily_loss_floor") if k in nueva["risk_limits"]}}
        self.cuenta = fusion
        if not de_flujo and nueva.get("risk"):
            self._riesgo_t = self.reloj()

    def _equity(self):
        """Equity de la plataforma. Con posición abierta sale de la última lectura de riesgo."""
        saldo = self._saldo()
        if saldo is None:
            return None
        if not self.posiciones:
            return saldo
        riesgo = (self.cuenta or {}).get("risk") or {}
        if (riesgo.get("equity") is not None and self._riesgo_t is not None
                and self.reloj() - self._riesgo_t <= 2 * self.cfg.control_riesgo_s):
            return dec(riesgo["equity"])
        return self.eq_estimada

    def eq_ref(self):
        """Equity en la escala de Ascent. En Sandbox es 5.000 más la variación neta conciliada."""
        equity = self._equity()
        if equity is None:
            return None
        if self.modo == SANDBOX:
            partida = dec(self.libro.riesgo()["punto_partida"])
            return None if partida is None else INICIO + equity - partida
        return equity

    @property
    def nivel(self):
        if self.modo == SANDBOX:
            return self.config.nivel_declarado or 1
        return self._nivel_plataforma

    @property
    def meta(self):
        return meta_de(self.nivel) if self.nivel else None

    # ── arranque y conciliación ──────────────────────────────────────────────────────────
    def iniciar(self):
        """Reconstruye el estado antes de admitir decisiones."""
        with self._candado:
            self.libro.limpiar_transitorios()
            self._emitir("EJ_SESION", entorno=self.cliente.entorno.nombre, version=VERSION, sesion=self.sesion,
                         nivel_declarado=self.config.nivel_declarado,
                         vence_declarado=self.config.vence_declarado_utc, autorizacion=self.aut.describir(),
                         limites=dict(riesgo_usd=self.limites.riesgo, nocional_max_usd=self.limites.nocional,
                                      perdida_diaria_usd=self.limites.perdida_dia,
                                      reserva_usd=self.limites.reserva, racha=self.limites.racha))
            self._recuperar_operaciones()
            try:
                copias = self.cliente.copias()
                yo = self.libro.cuenta
                self._copia = any((c.get("enabled") or c.get("stop_cleanup_pending"))
                                  and (c.get("source_account_id") == yo
                                       or any(t.get("account_id") == yo for t in c.get("targets") or []))
                                  for c in copias)
            except FALLOS_RED:
                self._copia = None
            ok = self.conciliar("inicio", critico=True)
            viva = self.libro.intencion_viva()
            if viva and viva["estado"] in ("ENVIADA", "INCIERTA"):
                self._resolver_incierta(viva)
            self._estado_periodico(forzar=True)
            return ok

    def _recuperar_operaciones(self):
        """Operaciones que quedaron a medias en el arranque anterior."""
        for op in self.libro.operaciones(estados=("PREPARADA", "ENVIADA", "INCIERTA")):
            intencion = self.libro.intencion(op["intencion_id"]) if op["intencion_id"] else None
            if op["estado"] == "PREPARADA":
                # Se guardó pero nunca se marcó como enviada: no salió de la PC.
                self.libro.actualizar_operacion(op["id"], estado="ABANDONADA", resuelta=self.reloj(),
                                                detalle="El proceso terminó antes de enviar")
                if op["clase"] == "ENTRADA" and intencion and intencion["estado"] == "PREPARADA":
                    self.libro.actualizar_intencion(intencion["id"], estado="SIN_EFECTO",
                                                    motivo="El proceso terminó antes de enviar")
                    self.libro.cerrar_propuesta(intencion["propuesta_id"], "SIN_EFECTO", "nunca se envió")
                    self._emitir("EJ_SIN_EFECTO", intencion_id=intencion["id"],
                                 client_order_id=intencion["client_order_id"],
                                 motivo="El proceso terminó antes de enviar")
            elif op["clase"] == "ENTRADA":
                self.libro.actualizar_operacion(op["id"], estado="INCIERTA")
                if intencion and intencion["estado"] in ("ENVIADA", "PREPARADA"):
                    self.libro.actualizar_intencion(intencion["id"], estado="INCIERTA",
                                                    motivo="Reinicio antes del acuse")
                self._bloquear("RESPUESTA_INCIERTA", "Entrada enviada sin acuse antes del reinicio")
                self._emitir("EJ_INCIERTA", intencion_id=op["intencion_id"], client_order_id=op["client_order_id"],
                             motivo="Reinicio antes del acuse. Se busca la orden existente.")
            else:
                # Cierres, cancelaciones y cambios de salidas: su efecto se lee del estado conciliado.
                self.libro.actualizar_operacion(op["id"], estado="CONCILIADA", resuelta=self.reloj(),
                                                detalle="Resultado leído de la plataforma al reiniciar")

    def conciliar(self, motivo="", critico=False):
        """Lee cuenta, órdenes de trabajo, posiciones y fills. La plataforma manda."""
        with self._candado:
            try:
                cuenta = self.cliente.cuenta_detalle(critico)
                ordenes = self.cliente.ordenes_activas(critico)
                posiciones = self.cliente.posiciones(critico)
                if self.politica is None or motivo in ("inicio", "política"):
                    self.politica = self.cliente.politica(critico)
                    self._politica_t = self.reloj()
                self._fusionar_cuenta(cuenta)
                recuperados = self._recuperar_fills(critico)
            except FALLOS_RED as error:
                self._bloquear("SIN_SINCRONIZAR", f"Conciliación fallida: {error}")
                self._emitir("EJ_CONCILIACION", resultado="FALLIDA", motivo=motivo, detalle=str(error))
                return False
            self._aplicar_estado(ordenes, posiciones)
            self.ultima_sync = self.reloj()
            self._evaluar()
            viva = self.libro.intencion_viva()
            self._emitir("EJ_CONCILIACION", resultado="OK", motivo=motivo, fills_recuperados=recuperados,
                         posiciones=len(self.posiciones), ordenes=len(self.ordenes),
                         intencion=viva["estado"] if viva else None)
            return True

    def _recuperar_fills(self, critico=False):
        """Histórico paginado, del más nuevo hacia atrás, hasta el último fill ya procesado."""
        viva = self.libro.intencion_viva()
        hay_base = self.libro.ultimo_fill() is not None
        horizonte = (viva["creada"] - 120) * 1000 if viva else None
        nuevos, cursor, completo = [], None, False
        for _ in range(MAX_PAGINAS_FILLS):
            items, hay_mas, cursor = self.cliente.fills(cursor=cursor, critico=critico)
            for item in items:
                if self.libro.fill_visto(item.get("id")):
                    completo = True
                    break
                t = item.get("settled_at")
                if not hay_base and horizonte is not None and isinstance(t, (int, D)) and t < horizonte:
                    completo = True
                    break
                nuevos.append(item)
                if not hay_base and viva is None:
                    completo = True     # primer arranque: basta la marca del fill más reciente
                    break
            if completo or not hay_mas or not cursor:
                completo = True
                break
        if not completo:
            self._bloquear("FILLS_INCOMPLETOS", "El histórico de fills no alcanzó el último fill procesado", True)
        for item in reversed(nuevos):
            self._procesar_fill(self._fill_de_rest(item), origen="rest", base=not hay_base and viva is None)
        return len(nuevos)

    def _aplicar_estado(self, ordenes, posiciones):
        self.ordenes = {o["id"]: o for o in ordenes if o.get("status") in ACTIVAS}
        self.posiciones = {p["id"]: p for p in posiciones if p.get("status", "open") == "open"}
        self._ver_cuenta()
        for orden in list(self.ordenes.values()):
            self._ver_orden(orden)
        viva = self.libro.intencion_viva()
        if viva:
            # Una orden propia que ya no trabaja y sigue sin estado final se consulta por su id.
            if viva["order_id"] and viva["estado"] == "ACEPTADA" and viva["order_id"] not in self.ordenes:
                self._consultar_orden(viva)
            self._vincular_posicion()
            self._verificar_tamano()
            viva = self.libro.intencion_viva()
            if (viva and viva["position_id"] and viva["position_id"] not in self.posiciones
                    and viva["estado"] in ("PARCIAL", "LLENA", "PROTEGIDA", "CERRANDO")):
                self._cierre_detectado(viva)
            elif viva and viva["estado"] == "CERRANDO":
                self._confirmar_cierre(viva, conciliado=True)
        self._detectar_externos()
        self._revisar_proteccion()

    # ── cuenta, nivel y bloqueos calculados ──────────────────────────────────────────────
    def _ver_cuenta(self):
        cuenta = self.cuenta or {}
        saldo, inicial = self._saldo(), dec(cuenta.get("starting_balance"))
        riesgo = cuenta.get("risk") or {}
        limites = cuenta.get("risk_limits") or {}
        restante = dec(riesgo["remaining_profit"]) if riesgo.get("remaining_profit") is not None \
            else dec(limites.get("remaining_profit"))
        piso = dec(riesgo.get("max_drawdown_floor")) or dec(limites.get("max_drawdown_floor"))
        diario = riesgo.get("daily_loss_floor") if "daily_loss_floor" in riesgo else limites.get("daily_loss_floor")
        meta = saldo + restante if saldo is not None and restante is not None else None
        estado = cuenta.get("status")
        previo = self.libro.riesgo()
        distintas = []
        if inicial is not None and inicial != INICIO:
            distintas.append(f"saldo inicial {inicial} en lugar de {INICIO}")
        if piso is not None and piso != PISO:
            distintas.append(f"piso {piso} en lugar de {PISO}")
        if diario is not None:
            distintas.append("la cuenta tiene límite de pérdida diaria y Ascent no lo publica")
        self._meta_plataforma = meta
        self._nivel_plataforma = nivel_por_meta(meta) if inicial == INICIO else None
        if self._nivel_plataforma is None and meta is not None:
            distintas.append(f"meta {meta} sin correspondencia con un nivel de Ascent")
        self._reglas_distintas = distintas

        if self.modo == SANDBOX and previo["punto_partida"] is None and saldo is not None \
                and not self.posiciones and self.libro.intencion_viva() is None:
            self.libro.guardar_riesgo(punto_partida=saldo)
            self._emitir("EJ_REFERENCIA", punto_partida=saldo, equity_referencia=INICIO,
                         nota="Referencia Ascent de USD 5.000 desde un punto de partida conciliado")

        transicion = None
        if previo["estado_cuenta"] is not None and estado != previo["estado_cuenta"]:
            transicion = f"estado de la cuenta {previo['estado_cuenta']} → {estado}"
        elif previo["meta"] is not None and meta is not None and abs(dec(previo["meta"]) - meta) > D("0.01"):
            transicion = f"meta {previo['meta']} → {meta}"
        elif previo["saldo_inicial"] is not None and inicial is not None and dec(previo["saldo_inicial"]) != inicial:
            transicion = f"saldo inicial {previo['saldo_inicial']} → {inicial}"
        if estado is not None or meta is not None:
            self.libro.guardar_riesgo(estado_cuenta=estado, meta=meta if meta is not None else previo["meta"],
                                      saldo_inicial=inicial if inicial is not None else previo["saldo_inicial"],
                                      nivel=self._nivel_plataforma)
        if transicion:
            # La plataforma resuelve los cambios de nivel. Nunca se rearma solo, aunque el ID sea el mismo.
            self.aut.desarmar("transición de nivel o de estado de la cuenta")
            self._bloquear("TRANSICION_NIVEL", transicion, persistente=True)
            self._emitir("EJ_NIVEL", detalle=transicion, nivel_anterior=previo["nivel"],
                         nivel_nuevo=self._nivel_plataforma, meta=meta, estado_cuenta=estado)
        self._ver_meta(previo, estado)

    def _ver_meta(self, previo, estado):
        """Avisa al titular cuando se alcanza la meta. La decisión de cobro es suya, en la plataforma."""
        nivel = previo["nivel"] if self.modo != SANDBOX else self.nivel
        eq = self.eq_ref()
        if not nivel:
            return
        alcanzada = (eq is not None and eq >= meta_de(nivel)) or (
            self.modo != SANDBOX and estado == "passed" and previo["estado_cuenta"] == "active")
        if not alcanzada:
            return
        if self._bloquear("META_ALCANZADA", f"Meta del nivel {nivel} alcanzada", persistente=True):
            if nivel == NIVEL_OBJETIVO:
                self._emitir("EJ_META_NIVEL_4", nivel=nivel, meta=meta_de(nivel),
                             aviso="Meta del nivel 4 alcanzada. Revisá en la plataforma la decisión de cobro "
                                   "(Cash Out o Climb). AscentLab no la toma ni la automatiza.")
            else:
                self._emitir("EJ_META", nivel=nivel, meta=meta_de(nivel), referencia=self.modo == SANDBOX,
                             aviso="Meta alcanzada. La plataforma resuelve el cambio de nivel.")

    def _dia_utc(self):
        """Fija la base del día UTC con la primera equity conciliada. True si empezó un día nuevo."""
        eq = self.eq_ref()
        if eq is None or not self.control.al_dia(self.reloj(), eq):
            return False
        self._emitir("EJ_RIESGO", motivo="DIA_NUEVO", base_dia=eq,
                     nota="Base diaria, racha y pausa diaria se renuevan por día UTC. "
                          "Los demás bloqueos no cambian.")
        return True

    def _evaluar(self):
        """Sincroniza los bloqueos calculados con el estado conciliado."""
        self._dia_utc()
        causas = {}
        cuenta, politica = self.cuenta, self.politica
        if cuenta is None or self.ultima_sync is None and self.flujo_ok is not True:
            causas["SIN_SINCRONIZAR"] = "Todavía no hay un estado conciliado con la plataforma"
        else:
            if cuenta.get("status") != "active":
                causas["CUENTA_INACTIVA"] = f"Estado de la cuenta: {cuenta.get('status')}"
            if cuenta.get("locked_out"):
                causas["NEGOCIACION_BLOQUEADA"] = "Bloqueo del trader activo"
        if politica is None:
            causas.setdefault("SIN_SINCRONIZAR", "Sin política de trading de la cuenta")
        else:
            if politica.get("manual_trading_blocked"):
                causas["NEGOCIACION_BLOQUEADA"] = "La plataforma bloquea instrucciones manuales o de API"
            if politica.get("opening_exposure_restricted"):
                causas["APERTURA_RESTRINGIDA"] = "La plataforma restringe abrir exposición"
            if politica.get("restriction"):
                causas["SOLO_REDUCCION"] = "Cuenta en modo de solo reducción"
            if politica.get("copy_follower_locked") or politica.get("copy_scope_blocked") or politica.get("copy_stop"):
                causas["COPIA_ACTIVA"] = "La política informa un bloqueo o una detención de copia"
            if politica.get("payout_pending"):
                causas["PAGO_PENDIENTE"] = "Hay un pago pendiente en la cuenta"
            if (politica.get("trading_halt") or {}).get("platform"):
                causas["PLATAFORMA_DETENIDA"] = "La plataforma detuvo la negociación"
            if (politica.get("competition") or {}).get("opening_exposure_restricted"):
                causas["COMPETENCIA"] = "Restricción de competencia activa"
        if self._copia:
            causas["COPIA_ACTIVA"] = "La cuenta participa en un grupo de copia habilitado"
        elif self._copia is None:
            causas["INFORMACION_CRITICA"] = "No se pudo comprobar si hay grupos de copia"
        if self.modo != SANDBOX:
            declarado = self.config.nivel_declarado
            if self._nivel_plataforma is None or declarado is None or declarado != self._nivel_plataforma:
                causas["NIVEL_INCIERTO"] = (f"Nivel inferido {self._nivel_plataforma} y declarado {declarado}. "
                                            "Deben coincidir.")
            if self._reglas_distintas:
                causas["REGLAS_DISTINTAS"] = "; ".join(self._reglas_distintas)
            # La API no informa el vencimiento del nivel: lo declara el titular y se controla acá.
            vence = self.config.vence_declarado_utc
            if vence is None:
                causas["VENCIMIENTO"] = "Falta declarar el vencimiento del nivel (la API no lo informa)"
            elif self.reloj() >= leer_fecha(vence) - 300:
                causas["VENCIMIENTO"] = f"El nivel vence o venció a las {vence}"
        if cuenta is not None and (self.eq_ref() is None or self.control.estado()["base_dia"] is None):
            causas.setdefault("INFORMACION_CRITICA", "Sin equity de referencia conciliada")
        if self.flujo_ok is False:
            causas["FLUJO"] = self.flujo_causa or "Flujo de cuenta sin coherencia"
        estado_riesgo = self.control.estado()
        if estado_riesgo["pausa"]:
            causas["PAUSA_DIARIA"] = "Pérdida diaria o racha de pérdidas. Se levanta el próximo día UTC."
        if estado_riesgo["corte"]:
            self._bloquear("CORTE_INTERNO", "Equity en la reserva sobre el piso", persistente=True)
        vigentes = self.libro.bloqueos()
        for causa in CALCULADOS:
            if causa in causas:
                self._bloquear(causa, causas[causa])
            elif causa in vigentes:
                self._desbloquear(causa)

    def _detectar_externos(self):
        """Posiciones u órdenes que este ejecutor no creó. No se apropia de ellas."""
        viva = self.libro.intencion_viva()
        ajenas = []
        for p in self.posiciones.values():
            if not (viva and p["id"] == viva["position_id"]):
                ajenas.append(f"posición en {p.get('market_id')}")
        propias = self._cids_propios(viva)
        for o in self.ordenes.values():
            if viva and (self._es_entrada(o, viva) or self._rol_salida(o, viva)
                         or o.get("client_order_id") in propias):
                continue
            if self._de_una_intencion_previa(o):
                continue                # orden propia de una operación ya cerrada: no es actividad externa
            ajenas.append(f"orden {o.get('type')} en {o.get('market_id')}")
        if ajenas:
            self._bloquear("ACTIVIDAD_EXTERNA", "Sin conciliar: " + ", ".join(sorted(set(ajenas))[:6]), True)
        return ajenas

    def _de_una_intencion_previa(self, orden):
        return self.libro.intencion_por_identificadores(
            orden.get("client_order_id"), orden.get("id"), orden.get("parent_order_id"))[0] is not None

    def _residuales(self):
        """Órdenes propias que siguen trabajando sin una operación viva. Se cancelan de a una."""
        if self.libro.intencion_viva() is not None or not self.ordenes or not self._toca("residuales", 30):
            return
        if not any(self._de_una_intencion_previa(o) for o in self.ordenes.values()):
            return
        try:        # primero una lectura fresca: lo que hay en memoria puede ser un evento viejo
            actuales = self.cliente.ordenes_activas(critico=True)
        except FALLOS_RED:
            return
        self.ordenes = {o["id"]: o for o in actuales if o.get("status") in ACTIVAS}
        for orden in [o for o in self.ordenes.values() if self._de_una_intencion_previa(o)]:
            puede = self.aut.reducir and getattr(self.cliente, "ESCRIBE", False)
            self._emitir("EJ_RESIDUAL", order_id=orden["id"], mercado=orden.get("market_id"),
                         accion="CANCELAR" if puede else "ALERTA_MANUAL",
                         nota="Orden propia que siguió trabajando después del cierre de su operación.")
            if puede:
                try:
                    self.cliente.cancelar_orden(orden["id"])
                except (FALLOS_RED + (EscrituraBloqueada,)):
                    pass
        self._detectar_externos()

    def _cids_propios(self, viva):
        if not viva:
            return set()
        return {op["client_order_id"] for op in self.libro.operaciones(intencion_id=viva["id"])
                if op["client_order_id"]}

    # ── propuesta y entrada ──────────────────────────────────────────────────────────────
    def proponer(self, decision, ventana_t, contexto="", candidatos=None):
        """Registra una propuesta LONG o SHORT. La misma sesión y ventana no se duplican."""
        with self._candado:
            p, nueva = self.libro.registrar_propuesta(
                self.sesion, utc(ventana_t), decision["mercado"], decision["accion"], decision["stop_pb"],
                decision["objetivo_pb"], self.nivel, ventana_t + 60, ventana_t + 60 + self.cfg.vigencia_envio_s,
                decision.get("fundamento", ""), contexto, candidatos)
            if nueva:
                self._emitir("EJ_PROPUESTA", propuesta_id=p["id"], sesion=self.sesion, ventana=p["ventana"],
                             mercado=p["mercado"], accion=p["accion"], stop_pb=p["stop_pb"],
                             objetivo_pb=p["objetivo_pb"], nivel=p["nivel"], vigente_desde=utc(p["vigente_desde"]),
                             plazo=utc(p["vigente_hasta"]), fundamento=p["fundamento"],
                             contexto_sha256=contexto or None,
                             candidatos=list(candidatos) if candidatos is not None else None)
            return p

    def _resultado(self, propuesta_id):
        p = self.libro.propuesta(propuesta_id)
        i = self.libro.intencion_de_propuesta(propuesta_id)
        return dict(propuesta_id=propuesta_id, estado=i["estado"] if i else p["estado"],
                    motivo=(i or p).get("motivo"), intencion_id=i["id"] if i else None,
                    client_order_id=i["client_order_id"] if i else None, order_id=i["order_id"] if i else None)

    def _vetar(self, p, motivo, etapa="local", **extra):
        estado = "VENCIDA" if "vencida" in motivo else "VETADA"
        self.libro.cerrar_propuesta(p["id"], estado, motivo)
        self._emitir("EJ_VETO", propuesta_id=p["id"], ventana=p["ventana"], mercado=p["mercado"],
                     motivo=motivo, etapa=etapa, **extra)
        return self._resultado(p["id"])

    def _puerta(self, p):
        """Todos los controles que no necesitan la red. Lanza Veto antes de cualquier envío."""
        if not getattr(self.cliente, "ESCRIBE", False) or self.modo == LIVE_READ_ONLY:
            raise Veto("modo de solo lectura: no se envían órdenes")
        if not self.aut.abrir:
            raise Veto(f"sesión sin armar: {self.aut.causa}")
        if self.aut.cuenta != self.libro.cuenta or (self.modo == LIVE and self.aut.nivel != self.nivel):
            raise Veto("la autorización no corresponde a esta cuenta y a este nivel")
        ahora = self.reloj()
        if ahora > p["vigente_hasta"]:
            raise Veto("propuesta vencida: pasó el plazo de envío")
        if ahora < p["vigente_desde"] - 1:
            raise Veto("todavía no llegó la apertura prevista para esta propuesta")
        causas = self.libro.bloqueos()
        if causas:
            raise Veto("entradas bloqueadas: " + ", ".join(sorted(causas)))
        if self.libro.intencion_viva() is not None:
            raise Veto("ya existe una posición, una entrada pendiente o una respuesta incierta")
        if p["nivel"] != self.nivel:
            raise Veto("el nivel cambió desde la propuesta")
        if p["candidatos"] is not None:
            if p["mercado"] not in json.loads(p["candidatos"]):
                raise Veto("el mercado no pertenece al conjunto que vio Codex")
        if not self._fresco():
            raise Veto("estado sin conciliar recientemente con la plataforma")

    def _fresco(self):
        return self.flujo_ok is True or (self.ultima_sync is not None
                                         and self.reloj() - self.ultima_sync <= self.cfg.sincronizacion_max_s)

    def _reglas(self, simbolo):
        if self._catalogo is None:
            self._catalogo = self.cliente.mercados()
        reglas = reglas_de(simbolo, self._catalogo)
        self._reglas_id[reglas.market_id] = reglas
        detenidas = (self.politica or {}).get("trading_halt", {}).get("categories") or []
        if reglas.categoria and reglas.categoria in detenidas:
            raise Veto(f"la plataforma detuvo la categoría {reglas.categoria}")
        return reglas

    def _fresca(self, cot):
        if abs(self.reloj() - cot.t) > self.cfg.cotizacion_max_s:
            raise Veto("cotización vieja o reloj desincronizado")

    def _planificar(self, p, reglas):
        if self._politica_t is None or self.reloj() - self._politica_t > 300:
            self.politica = self.cliente.politica()
            self._politica_t = self.reloj()
            self._evaluar()
            if self.libro.bloqueos():
                raise Veto("entradas bloqueadas: " + ", ".join(sorted(self.libro.bloqueos())))
        eq, base = self.eq_ref(), self.control.estado()["base_dia"]
        if eq is None or base is None:
            raise Veto("sin equity de referencia conciliada")
        lado = "buy" if p["accion"] == "LONG" else "sell"
        riesgo = (self.cuenta or {}).get("risk") or {}
        disponible = dec(riesgo.get("available_balance")) or dec((self.cuenta or {}).get("available_balance"))
        argumentos = (p["mercado"], p["accion"], p["stop_pb"], p["objetivo_pb"])
        primera = cotizacion_de(self.cliente.cotizacion(reglas.market_id, lado, max(reglas.minimo, reglas.paso)))
        self._fresca(primera)
        previo = dimensionar(*argumentos, primera, reglas, self.limites, self.cfg, eq, base, self.politica, disponible)
        final = cotizacion_de(self.cliente.cotizacion(reglas.market_id, lado, previo.cantidad))
        self._fresca(final)
        if final.ejecutable is False:
            raise Veto("la plataforma informa que ese tamaño no es ejecutable ahora")
        return dimensionar(*argumentos, final, reglas, self.limites, self.cfg, eq, base, self.politica,
                           disponible, cantidad_max=previo.cantidad)

    def ejecutar(self, propuesta_id):
        """Envía, a lo sumo una vez, la entrada de una propuesta registrada."""
        with self._candado:
            p = self.libro.propuesta(propuesta_id)
            if p is None:
                raise ErrorEjecucion("Propuesta desconocida")
            if p["estado"] != "REGISTRADA":
                return self._resultado(p["id"])          # doble clic o decisión repetida: nada nuevo
            if not self._fresco() and not self.libro.bloqueos() and self.aut.abrir:
                self.conciliar("previa a la entrada")       # sin flujo al día se lee el estado antes de abrir
            try:
                self._puerta(p)
                reglas = self._reglas(p["mercado"])
                plan = self._planificar(p, reglas)
                if self.reloj() > p["vigente_hasta"]:
                    raise Veto("propuesta vencida: pasó el plazo de envío")
            except Veto as veto:
                return self._vetar(p, veto.motivo)
            except FALLOS_RED as error:
                return self._vetar(p, f"sin datos confirmados para abrir ({error})")
            cuenta = self.libro.cuenta

            def cuerpo(cid):
                return {"account_id": cuenta, "market_id": reglas.market_id, "type": "market",
                        "side": plan.lado, "size": plan.cantidad, "expected_price": plan.esperado,
                        "slippage_tolerance_bps": plan.tolerancia_pb, "leverage": self.cfg.apalancamiento,
                        "margin_mode": self.cfg.modo_margen, "take_profit_price": plan.objetivo,
                        "stop_loss_price": plan.stop, "client_order_id": cid}

            datos = dict(mercado=p["mercado"], market_id=reglas.market_id, lado=plan.lado, cantidad=plan.cantidad,
                         esperado=plan.esperado, stop=plan.stop, objetivo=plan.objetivo, riesgo=plan.riesgo,
                         nivel=self.nivel, vigente_hasta=p["vigente_hasta"], saldo_previo=self._saldo())
            try:
                intencion, operacion = self.libro.crear_intencion(p["id"], datos, "/v1/orders", cuerpo)
            except EntradaBloqueada as error:
                return self._vetar(p, error.motivo)
            self._emitir("EJ_ENVIO", operacion="ENTRADA", propuesta_id=p["id"], intencion_id=intencion["id"],
                         client_order_id=intencion["client_order_id"], metodo="POST", ruta="/v1/orders",
                         mercado=p["mercado"], market_id=reglas.market_id, lado=plan.lado, cantidad=plan.cantidad,
                         precio_esperado=plan.esperado, stop=plan.stop, objetivo=plan.objetivo,
                         riesgo_estimado=plan.riesgo, nocional=plan.nocional, tolerancia_pb=plan.tolerancia_pb,
                         fuente_disparo=plan.fuente_disparo, referencia_equity=plan.referencia_equity,
                         cuerpo_sha256=operacion["cuerpo_sha256"])
            self._enviar_entrada(intencion, operacion)
            self._estado_periodico(forzar=True)
            return self._resultado(p["id"])

    def _enviar_entrada(self, i, op):
        self.libro.actualizar_operacion(op["id"], estado="ENVIADA", enviada=self.reloj(), intentos=1)
        i = self.libro.actualizar_intencion(i["id"], estado="ENVIADA")

        def sin_efecto(estado, motivo, etapa, **extra):
            self.libro.actualizar_operacion(op["id"], estado="FALLIDA" if estado == "SIN_EFECTO" else "RECHAZADA",
                                            resuelta=self.reloj(), detalle=motivo, **{
                                                k: v for k, v in extra.items() if k in ("http", "request_id", "order_id")})
            self.libro.actualizar_intencion(i["id"], estado=estado, motivo=motivo)
            self.libro.cerrar_propuesta(i["propuesta_id"], estado, motivo)
            self._emitir("EJ_VETO", propuesta_id=i["propuesta_id"], intencion_id=i["id"],
                         client_order_id=i["client_order_id"], mercado=i["mercado"], motivo=motivo, etapa=etapa,
                         **{k: v for k, v in extra.items() if k not in ("http",)}, http=extra.get("http"))

        try:
            orden, http = self.cliente.crear_orden(op["cuerpo"], op["idempotency_key"])
        except (ErrorSinEnvio, EscrituraBloqueada) as error:
            sin_efecto("SIN_EFECTO", f"La solicitud no salió: {error}", "transporte")
        except DestinoNoPermitido as error:
            self._bloquear("DESTINO", str(error), persistente=True)
            sin_efecto("SIN_EFECTO", f"Destino no permitido: {error}", "transporte")
        except ErrorConflicto as error:
            # Conflicto de idempotencia o de client_order_id: puede existir una orden. Se busca, no se crea otra.
            self._incierta(i, op, f"HTTP 409 {error.codigo}")
        except ErrorRechazo as error:
            if error.http in (401, 403):
                self._bloquear("CREDENCIAL", f"La plataforma rechazó la credencial o el permiso ({error.codigo})", True)
            sin_efecto("RECHAZADA", f"La plataforma rechazó la entrada: {error.codigo}. {error.mensaje}",
                       "plataforma", http=error.http, codigo=error.codigo, rule_id=error.rule_id,
                       request_id=error.request_id, order_id=error.order_id, retry_after=error.retry_after)
        except ErrorIncierto as error:
            self._incierta(i, op, str(error))
        else:
            self._acusar(i, op, orden, http)

    def _incierta(self, i, op, motivo):
        self.libro.actualizar_operacion(op["id"], estado="INCIERTA", detalle=motivo)
        self.libro.actualizar_intencion(i["id"], estado="INCIERTA", motivo=motivo)
        self._bloquear("RESPUESTA_INCIERTA", "Entrada enviada sin respuesta confirmada")
        self._emitir("EJ_INCIERTA", propuesta_id=i["propuesta_id"], intencion_id=i["id"],
                     client_order_id=i["client_order_id"],
                     motivo=f"{motivo}. Se busca la orden por su identificador. No se envía otra.")
        self._agenda["incierta"] = 0
        self._resolver_incierta(self.libro.intencion(i["id"]))

    def _operacion_de_entrada(self, i):
        ops = self.libro.operaciones(intencion_id=i["id"], clase="ENTRADA")
        return ops[0] if ops else None

    def _acusar(self, i, op, orden, http=None, recuperada=False):
        if orden.get("client_order_id") not in (None, i["client_order_id"]):
            return self._incierta(i, op, "La plataforma devolvió una orden con otro identificador")
        if op:
            self.libro.actualizar_operacion(op["id"], estado="ACUSADA", http=http, order_id=orden.get("id"),
                                            resuelta=self.reloj())
        if i["estado"] in ("PREPARADA", "ENVIADA", "INCIERTA"):
            i = self.libro.actualizar_intencion(i["id"], estado="ACEPTADA", order_id=orden.get("id"), motivo=None)
        self._desbloquear("RESPUESTA_INCIERTA")
        self._emitir("EJ_RECUPERADA" if recuperada else "EJ_ACEPTACION", propuesta_id=i["propuesta_id"],
                     intencion_id=i["id"], client_order_id=i["client_order_id"], order_id=orden.get("id"),
                     estado_plataforma=orden.get("status"), http=http,
                     nota="Aceptación no es ejecución. Se espera el fill informado por la plataforma.")
        self._ver_orden(orden)

    def _resolver_incierta(self, i):
        """Busca la orden por client_order_id. Si no existe y ya venció, confirma que no hubo efecto."""
        if i is None or i["estado"] not in ("ENVIADA", "INCIERTA") or not self._toca("incierta", 5):
            return False
        try:
            halladas = self.cliente.orden_por_cliente(i["client_order_id"], critico=True)
        except FALLOS_RED:
            return False
        if halladas:
            self._acusar(i, self._operacion_de_entrada(i), halladas[0], recuperada=True)
            if halladas[0].get("status") not in ACTIVAS:
                # La orden ya terminó: se lee de la plataforma qué posición y qué salidas dejó.
                self.conciliar("orden recuperada", critico=True)
            return True
        if self.reloj() <= i["vigente_hasta"] + ESPERA_SIN_EFECTO:
            return False                # todavía podría aparecer: se sigue bloqueado
        if not self.conciliar("respuesta incierta", critico=True):
            return False
        i = self.libro.intencion(i["id"])
        if i["estado"] != "INCIERTA":
            return True                 # la conciliación encontró la orden, el fill o la posición
        if any(p.get("market_id") == i["market_id"] for p in self.posiciones.values()):
            return False                # hay exposición en ese mercado: no se da por inexistente
        op = self._operacion_de_entrada(i)
        if op:
            self.libro.actualizar_operacion(op["id"], estado="SIN_EFECTO", resuelta=self.reloj(),
                                            detalle="La plataforma no registra la orden")
        self.libro.actualizar_intencion(i["id"], estado="SIN_EFECTO", motivo="La plataforma no registra la orden")
        self.libro.cerrar_propuesta(i["propuesta_id"], "SIN_EFECTO", "la plataforma no registra la orden")
        self._desbloquear("RESPUESTA_INCIERTA")
        self._emitir("EJ_SIN_EFECTO", propuesta_id=i["propuesta_id"], intencion_id=i["id"],
                     client_order_id=i["client_order_id"],
                     motivo="Entrada vencida sin orden, fill ni posición en la plataforma. No se reenvía.")
        return True

    def _consultar_orden(self, i):
        try:
            self._ver_orden(self.cliente.orden(i["order_id"], critico=True))
            return True
        except FALLOS_RED:
            return False

    # ── órdenes, fills y posiciones informados por la plataforma ─────────────────────────
    @staticmethod
    def _es_entrada(o, i):
        return (o.get("client_order_id") == i["client_order_id"]
                or (i["order_id"] is not None and o.get("id") == i["order_id"]))

    @staticmethod
    def _rol_salida(o, i):
        if o.get("id") is not None and o.get("id") == i["sl_order_id"]:
            return "stop_loss"
        if o.get("id") is not None and o.get("id") == i["tp_order_id"]:
            return "take_profit"
        if i["order_id"] and o.get("parent_order_id") == i["order_id"] \
                and o.get("bracket_role") in ("stop_loss", "take_profit"):
            return o["bracket_role"]
        return None

    def _llenado(self, i, orden=None):
        fills = self.libro.fills(i["id"], "ENTRADA")
        if fills:
            cantidad = sum((dec(f["cantidad"]) or D(0) for f in fills), D(0))
            bruto = sum(((dec(f["cantidad"]) or D(0)) * (dec(f["precio"]) or D(0)) for f in fills), D(0))
            return cantidad, (bruto / cantidad if cantidad else None)
        if orden is not None and orden.get("status") == "filled":
            acumulado = dec(orden.get("filled_size"))
            return (acumulado if acumulado else dec(orden.get("size")) or D(0)), dec(orden.get("fill_price"))
        return dec(i["llenado"]) or D(0), dec(i["precio_medio"])

    def _ver_orden(self, o, evento=None):
        oid, estado = o.get("id"), o.get("status")
        if estado in ACTIVAS:
            self.ordenes[oid] = o
        else:
            self.ordenes.pop(oid, None)
        i = self.libro.intencion_viva()
        if i is None:
            return
        if self._es_entrada(o, i):
            if i["estado"] in ("ENVIADA", "INCIERTA"):
                return self._acusar(i, self._operacion_de_entrada(i), o, recuperada=True)
            cambios = {}
            if not i["order_id"]:
                cambios["order_id"] = oid
            if o.get("stop_loss_order_id") and o["stop_loss_order_id"] != i["sl_order_id"]:
                cambios["sl_order_id"] = o["stop_loss_order_id"]
            if o.get("take_profit_order_id") and o["take_profit_order_id"] != i["tp_order_id"]:
                cambios["tp_order_id"] = o["take_profit_order_id"]
            if cambios:
                i = self.libro.actualizar_intencion(i["id"], **cambios)
            if estado == "filled":
                self._entrada_llena(i, o)
            elif estado in ("rejected", "expired", "canceled"):
                self._entrada_terminada(i, o)
            return
        rol = self._rol_salida(o, i)
        if rol:
            campo = "sl_order_id" if rol == "stop_loss" else "tp_order_id"
            if estado in ACTIVAS and i[campo] != oid:
                self.libro.actualizar_intencion(i["id"], **{campo: oid})
            if estado in ("canceled", "rejected", "expired") and evento is not None:
                self._emitir("EJ_SALIDA_NATIVA", intencion_id=i["id"], order_id=oid, rol=rol, estado=estado,
                             motivo=o.get("cancel_reason") or o.get("reject_reason"))

    def _entrada_llena(self, i, o):
        if i["estado"] not in ("ACEPTADA", "PARCIAL"):
            return
        if not self.libro.fills(i["id"], "ENTRADA"):
            # La orden figura ejecutada y todavía no se vio su fill: se lo busca para registrarlo una vez.
            try:
                self._recuperar_fills(critico=True)
            except FALLOS_RED:
                pass
            i = self.libro.intencion(i["id"])
            if i["estado"] not in ("ACEPTADA", "PARCIAL"):
                self._vincular_posicion()
                return
        self._fill_total_avisado.add(i["id"])
        cantidad, precio = self._llenado(i, o)
        i = self.libro.actualizar_intencion(i["id"], estado="LLENA", llenado=cantidad, precio_medio=precio,
                                            t_fill=i["t_fill"] or self.reloj())
        self._emitir("EJ_FILL_TOTAL", papel="ENTRADA", propuesta_id=i["propuesta_id"], intencion_id=i["id"],
                     client_order_id=i["client_order_id"], order_id=i["order_id"], mercado=i["mercado"],
                     lado=i["lado"], cantidad=cantidad, precio=precio, pedida=i["cantidad"],
                     origen="plataforma")
        self._vincular_posicion()

    def _entrada_terminada(self, i, o):
        if i["estado"] not in ("ACEPTADA", "PARCIAL"):
            return
        cantidad, precio = self._llenado(i)
        if cantidad > 0:
            # Cancelación o vencimiento con una parte ejecutada: hay exposición y se gestiona.
            i = self.libro.actualizar_intencion(i["id"], estado="LLENA", llenado=cantidad, precio_medio=precio,
                                                t_fill=i["t_fill"] or self.reloj())
            self._emitir("EJ_FILL_TOTAL", papel="ENTRADA", intencion_id=i["id"], order_id=i["order_id"],
                         mercado=i["mercado"], lado=i["lado"], cantidad=cantidad, precio=precio,
                         pedida=i["cantidad"], origen="plataforma",
                         nota=f"La orden terminó {o.get('status')} con una parte ejecutada")
            self._vincular_posicion()
            return
        rechazo = o.get("status") == "rejected"
        motivo = o.get("reject_reason") or o.get("cancel_reason") or o.get("status")
        estado = "RECHAZADA" if rechazo else "SIN_EFECTO"
        self.libro.actualizar_intencion(i["id"], estado=estado, motivo=f"Orden {o.get('status')}: {motivo}")
        self.libro.cerrar_propuesta(i["propuesta_id"], estado, str(motivo))
        self._emitir("EJ_VETO" if rechazo else "EJ_SIN_EFECTO", propuesta_id=i["propuesta_id"],
                     intencion_id=i["id"], client_order_id=i["client_order_id"], order_id=i["order_id"],
                     mercado=i["mercado"], etapa="plataforma" if rechazo else None,
                     motivo=f"La orden terminó {o.get('status')} sin ejecutarse ({motivo})",
                     rule_id=o.get("reject_rule_id"))

    @staticmethod
    def _fill_de_flujo(f):
        return dict(id=f.get("id"), order_id=f.get("order_id"), client_order_id=f.get("client_order_id"),
                    precio=dec(f.get("price")), cantidad=dec(f.get("size")), comision=dec(f.get("fee")),
                    pnl=dec(f.get("realized_pnl")), t=f.get("time"), lado=f.get("side"),
                    lado_despues=f.get("position_side_after"), tamano_despues=dec(f.get("position_size_after")),
                    market_id=f.get("market_id"), parent=None, rol=None)

    @staticmethod
    def _fill_de_rest(f):
        """En `GET /v1/fills` cada elemento es un objeto Order cuyo `id` es el del fill."""
        return dict(id=f.get("id"), order_id=f.get("partial_fill_root_order_id") or f.get("id"),
                    client_order_id=f.get("client_order_id"), precio=dec(f.get("fill_price")),
                    cantidad=dec(f.get("size")), comision=dec(f.get("fee")), pnl=dec(f.get("realized_pnl")),
                    t=f.get("settled_at"), lado=f.get("side"), lado_despues=f.get("position_side_after"),
                    tamano_despues=dec(f.get("position_size_after")), market_id=f.get("market_id"),
                    parent=f.get("parent_order_id"), rol=f.get("bracket_role"))

    def _papel(self, f, i):
        if i is None:
            return None
        if f["client_order_id"] == i["client_order_id"] or (i["order_id"] and f["order_id"] == i["order_id"]):
            return "ENTRADA"
        if f["order_id"] and f["order_id"] in (i["sl_order_id"], i["tp_order_id"]):
            return "SALIDA"
        if i["order_id"] and f["parent"] == i["order_id"]:
            return "SALIDA"
        if f["client_order_id"] and f["client_order_id"] in self._cids_propios(i):
            return "CIERRE"
        return None

    def _procesar_fill(self, f, origen="flujo", base=False):
        """Cada fill se cuenta una sola vez, por su id, venga del flujo, del replay o de REST."""
        if not f["id"] or self.libro.fill_visto(f["id"]):
            return False
        i = self.libro.intencion_viva()
        papel = "PREVIO" if base else self._papel(f, i)
        if papel is None:
            # Fill propio que llega tarde, con la intención ya cerrada: se anota y no cambia nada.
            previa, rol = self.libro.intencion_por_identificadores(f["client_order_id"], f["order_id"], f["parent"])
            if previa is not None and (i is None or previa["id"] != i["id"]):
                return self.libro.registrar_fill(f["id"], previa["id"], rol, origen, **{k: f[k] for k in (
                    "order_id", "client_order_id", "lado", "precio", "cantidad", "comision", "pnl", "t",
                    "lado_despues", "tamano_despues")})
        if papel is None and i is not None and f["market_id"] == i["market_id"] and f["order_id"]:
            # Puede ser una salida nativa que todavía no vimos trabajar: se pregunta por su id.
            try:
                orden = self.cliente.orden(f["order_id"], critico=True)
                if i["order_id"] and orden.get("parent_order_id") == i["order_id"]:
                    papel = "SALIDA"
                    f["rol"] = orden.get("bracket_role")
            except FALLOS_RED:
                pass
        if papel == "SALIDA" and not f["rol"]:
            f["rol"] = ("stop_loss" if f["order_id"] == i["sl_order_id"]
                        else "take_profit" if f["order_id"] == i["tp_order_id"] else None)
        if not self.libro.registrar_fill(f["id"], i["id"] if papel in ("ENTRADA", "SALIDA", "CIERRE") else None,
                                         papel or "AJENO", origen, **{k: f[k] for k in (
                                             "order_id", "client_order_id", "lado", "precio", "cantidad",
                                             "comision", "pnl", "t", "lado_despues", "tamano_despues")}):
            return False
        if papel == "PREVIO":
            return True
        if papel is None:
            self._bloquear("ACTIVIDAD_EXTERNA", f"Fill ajeno al ejecutor en {f['market_id']}", persistente=True)
            self._emitir("EJ_AJENO", fill_id=f["id"], market_id=f["market_id"],
                         nota="Ejecución que este ejecutor no originó. No se apropia de ella.")
            return True
        if papel == "ENTRADA":
            if i["estado"] in ("ENVIADA", "INCIERTA"):
                # El fill prueba que la orden existe aunque el acuse se haya perdido.
                op = self._operacion_de_entrada(i)
                if op:
                    self.libro.actualizar_operacion(op["id"], estado="ACUSADA", order_id=f["order_id"],
                                                    resuelta=self.reloj(), detalle="Confirmada por un fill")
                i = self.libro.actualizar_intencion(i["id"], estado="ACEPTADA", order_id=f["order_id"] or i["order_id"])
                self._desbloquear("RESPUESTA_INCIERTA")
                self._emitir("EJ_RECUPERADA", propuesta_id=i["propuesta_id"], intencion_id=i["id"],
                             client_order_id=i["client_order_id"], order_id=i["order_id"],
                             nota="Orden existente hallada por su fill. No se envió otra.")
            cantidad, precio = self._llenado(i)
            total = cantidad >= dec(i["cantidad"])
            if i["estado"] in ("ACEPTADA", "PARCIAL"):
                i = self.libro.actualizar_intencion(i["id"], estado="LLENA" if total else "PARCIAL",
                                                    llenado=cantidad, precio_medio=precio,
                                                    t_fill=i["t_fill"] or self.reloj())
            else:
                i = self.libro.actualizar_intencion(i["id"], llenado=cantidad, precio_medio=precio)
            repetido = total and i["id"] in self._fill_total_avisado
            if total:
                self._fill_total_avisado.add(i["id"])
            if not repetido:
                self._emitir("EJ_FILL_TOTAL" if total else "EJ_FILL_PARCIAL", papel="ENTRADA",
                             propuesta_id=i["propuesta_id"], intencion_id=i["id"], fill_id=f["id"],
                             client_order_id=i["client_order_id"], order_id=i["order_id"], mercado=i["mercado"],
                             lado=i["lado"], cantidad=f["cantidad"], precio=f["precio"], acumulado=cantidad,
                             pedida=i["cantidad"], comision=f["comision"], origen=origen)
            self._vincular_posicion()
            return True
        plano = f["lado_despues"] == "flat" or f["tamano_despues"] == 0
        self._emitir("EJ_FILL_TOTAL" if plano else "EJ_FILL_PARCIAL", papel=papel, rol=f["rol"],
                     intencion_id=i["id"], fill_id=f["id"], order_id=f["order_id"], mercado=i["mercado"],
                     cantidad=f["cantidad"], precio=f["precio"], comision=f["comision"],
                     tamano_despues=f["tamano_despues"], origen=origen)
        if plano:
            motivo = {"stop_loss": "STOP", "take_profit": "OBJETIVO"}.get(f["rol"]) if papel == "SALIDA" else None
            self._cierre_detectado(i, motivo=motivo)
        return True

    def _vincular_posicion(self):
        """Reconoce la posición que abrió la entrada propia. No adopta posiciones desconocidas."""
        i = self.libro.intencion_viva()
        if i is None or i["estado"] not in ("PARCIAL", "LLENA", "PROTEGIDA", "CERRANDO") or i["position_id"]:
            return
        lado = "long" if i["lado"] == "buy" else "short"
        candidatas = [p for p in self.posiciones.values()
                      if p.get("market_id") == i["market_id"] and p.get("side") == lado]
        if len(candidatas) != 1:
            return
        self.libro.actualizar_intencion(i["id"], position_id=candidatas[0]["id"])
        self._verificar_tamano()

    def _verificar_tamano(self):
        """Detecta que alguien agrandó a mano la posición gestionada. No se apropia del excedente."""
        i = self.libro.intencion_viva()
        if i is None or not i["position_id"] or i["estado"] not in ("LLENA", "PROTEGIDA"):
            return
        p = self.posiciones.get(i["position_id"])
        llenado = dec(i["llenado"]) or D(0)
        if p is not None and (dec(p.get("size")) or D(0)) > llenado + self._paso(i):
            self._bloquear("ACTIVIDAD_EXTERNA",
                           f"La posición en {i['mercado']} mide {p.get('size')} y el ejecutor llenó {llenado}", True)

    def _paso(self, i):
        reglas = self._reglas_id.get(i["market_id"])
        return reglas.paso / 2 if reglas else MINIMA

    def _tick(self, i):
        reglas = self._reglas_id.get(i["market_id"])
        return reglas.tick if reglas else MINIMA

    # ── protección de la exposición ──────────────────────────────────────────────────────
    def _esperado(self, i):
        """Cantidad que debería seguir abierta según los fills propios: entradas menos salidas."""
        reducido = sum((dec(f["cantidad"]) or D(0) for f in self.libro.fills(i["id"])
                        if f["papel"] in ("SALIDA", "CIERRE")), D(0))
        return max(D(0), (dec(i["llenado"]) or D(0)) - reducido)

    def _proteccion(self, i, fresco=False):
        posicion = self.posiciones.get(i["position_id"]) if i["position_id"] else None
        esperado = self._esperado(i)
        tamano = dec(posicion.get("size")) if posicion else esperado
        if fresco and posicion:
            self._tamano_leido = (i["id"], tamano)
        # Un evento de posición atrasado no alcanza para confirmar: los tamaños deben coincidir.
        coherente = (posicion is None or abs(tamano - esperado) <= self._paso(i)
                     or self._tamano_leido == (i["id"], tamano))
        salida = "sell" if i["lado"] == "buy" else "buy"

        def pata(rol, previsto):
            validas = [o for o in self.ordenes.values()
                       if self._rol_salida(o, i) == rol and o.get("status") in ACTIVAS and o.get("side") == salida
                       and o.get("reduce_only") is True and o.get("market_id") == i["market_id"]]
            cantidad = sum((dec(o.get("size")) or D(0) for o in validas), D(0))
            precios = [dec(o.get("trigger_price")) or dec(o.get("limit_price")) for o in validas]
            precio_ok = bool(precios) and all(p is not None and abs(p - previsto) <= self._tick(i) for p in precios)
            return dict(order_id=validas[0]["id"] if validas else None, precio=precios[0] if precios else None,
                        cantidad=cantidad, estado=validas[0].get("status") if validas else None,
                        completa=bool(validas) and precio_ok and abs(cantidad - tamano) <= self._paso(i))

        sl, tp = pata("stop_loss", dec(i["stop"])), pata("take_profit", dec(i["objetivo"]))
        if sl["completa"] and tp["completa"] and coherente:
            estado = "CONFIRMADA"
        elif sl["cantidad"] > 0 or tp["cantidad"] > 0:
            estado = "PARCIAL"
        else:
            estado = "FALTANTE"
        return dict(estado=estado, sl=sl, tp=tp, tamano=tamano)

    def _revisar_proteccion(self, forzar=False):
        """Se vuelve a comprobar después de cada fill y de cada cambio en la posición."""
        i = self.libro.intencion_viva()
        if i is None or i["estado"] not in ("PARCIAL", "LLENA", "PROTEGIDA") or (dec(i["llenado"]) or D(0)) <= 0:
            return None
        proteccion = self._proteccion(i)
        if proteccion["estado"] == "CONFIRMADA":
            self._marcar_protegida(i, proteccion)
            return proteccion
        en_gracia = self.reloj() - (i["t_fill"] or self.reloj()) < self.cfg.gracia_proteccion_s
        if en_gracia and not forzar and i["estado"] != "PROTEGIDA":
            return proteccion           # las salidas nativas se crean después del fill
        if i["estado"] == "PROTEGIDA":
            self.libro.actualizar_intencion(i["id"], estado="LLENA")
        self._emergencia(self.libro.intencion(i["id"]), proteccion)
        return proteccion

    def _marcar_protegida(self, i, proteccion):
        if i["estado"] != "LLENA":
            return
        self.libro.actualizar_intencion(i["id"], estado="PROTEGIDA")
        self._emitir("EJ_PROTECCION", estado="CONFIRMADA", intencion_id=i["id"], order_id=i["order_id"],
                     mercado=i["mercado"], cantidad_protegida=proteccion["tamano"],
                     sl=proteccion["sl"], tp=proteccion["tp"],
                     nota="Un stop reduce el riesgo. No garantiza el precio de salida.")
        if self.libro.cerrar_incidente("EXPOSICION_SIN_PROTECCION", "Protección confirmada por la plataforma"):
            self._emitir("EJ_EMERGENCIA", accion="RESTABLECER_PROTECCION", resultado="CONFIRMADA",
                         intencion_id=i["id"])

    def _emergencia(self, i, proteccion):
        """Gestión de exposición sin protección. No depende de Codex ni del panel."""
        if self._en_emergencia or not self._toca("emergencia", 5):
            return
        self._en_emergencia = True
        try:
            # Primero se concilia la cantidad existente: una vista vieja no es un incidente.
            sin_lectura = None
            try:
                ordenes = self.cliente.ordenes_activas(critico=True)
                posiciones = self.cliente.posiciones(critico=True)
            except FALLOS_RED as error:
                sin_lectura = str(error)
            posicion = None
            if sin_lectura is None:
                self.ordenes = {o["id"]: o for o in ordenes if o.get("status") in ACTIVAS}
                self.posiciones = {p["id"]: p for p in posiciones}
                self.ultima_sync = self.reloj()
                for orden in list(self.ordenes.values()):
                    self._ver_orden(orden)
                self._vincular_posicion()
                i = self.libro.intencion(i["id"])
                if i["estado"] in FINALES_INTENCION:
                    return
                posicion = self.posiciones.get(i["position_id"]) if i["position_id"] else None
                if posicion is None:
                    self._cierre_detectado(i)
                    return
                proteccion = self._proteccion(i, fresco=True)
                esperado, real = self._esperado(i), dec(posicion.get("size")) or D(0)
                if real < esperado - self._paso(i):
                    self._bloquear("ACTIVIDAD_EXTERNA", f"La posición en {i['mercado']} mide {real} y el "
                                   f"ejecutor esperaba {esperado}: fue reducida fuera del ejecutor", True)
                self._verificar_tamano()
                if proteccion["estado"] == "CONFIRMADA":
                    self._agenda["emergencia"] = 0
                    if i["estado"] == "PROTEGIDA":
                        return
                    self._marcar_protegida(i, proteccion)
                    return
            self._bloquear("INCIDENTE_PROTECCION", f"Exposición en {i['mercado']} sin protección confirmada", True)
            _, nuevo = self.libro.abrir_incidente("EXPOSICION_SIN_PROTECCION",
                                                  f"{i['mercado']}: protección {proteccion['estado']}")
            if nuevo:
                self._emitir("EJ_PROTECCION", estado=proteccion["estado"], intencion_id=i["id"],
                             order_id=i["order_id"], mercado=i["mercado"], cantidad_protegida=min(
                                 proteccion["sl"]["cantidad"], proteccion["tp"]["cantidad"]),
                             cantidad_expuesta=proteccion["tamano"], sl=proteccion["sl"], tp=proteccion["tp"])
            alertar = nuevo or self._toca("alerta_manual", 60)
            if sin_lectura is not None:
                if alertar:
                    self._emitir("EJ_EMERGENCIA", accion="ALERTA_MANUAL", intencion_id=i["id"], mercado=i["mercado"],
                                 resultado=f"Sin conexión ni certeza ({sin_lectura}). El incidente queda abierto.")
                return
            if not getattr(self.cliente, "ESCRIBE", False) or not self.aut.reducir:
                if alertar:
                    self._emitir("EJ_EMERGENCIA", accion="ALERTA_MANUAL", intencion_id=i["id"], mercado=i["mercado"],
                                 resultado="Sin sesión autorizada para operar. Intervención manual en la plataforma.")
                return
            if self._restablecer(i, posicion, proteccion):
                self.libro.actualizar_intencion(i["id"], estado="PROTEGIDA")
                self.libro.cerrar_incidente("EXPOSICION_SIN_PROTECCION", "Protección restablecida")
                self._emitir("EJ_EMERGENCIA", accion="RESTABLECER_PROTECCION", resultado="CONFIRMADA",
                             intencion_id=i["id"], mercado=i["mercado"])
                final = self._proteccion(self.libro.intencion(i["id"]))
                self._emitir("EJ_PROTECCION", estado="RESTABLECIDA", intencion_id=i["id"], mercado=i["mercado"],
                             cantidad_protegida=final["tamano"], sl=final["sl"], tp=final["tp"])
                return
            self._emitir("EJ_EMERGENCIA", accion="CERRAR", intencion_id=i["id"], mercado=i["mercado"],
                         resultado="No se pudo restablecer la protección. Se cierra la exposición gestionada.")
            self._cerrar(i, "EMERGENCIA_SIN_PROTECCION")
        finally:
            self._en_emergencia = False

    def _restablecer(self, i, posicion, proteccion):
        """Vuelve a colocar stop y objetivo con `PUT /positions/{id}/exit-orders`."""
        tamano = dec(posicion.get("size"))
        activas = [o for o in self.ordenes.values() if self._rol_salida(o, i)]
        esperadas = [{"order_id": o["id"],
                      "execution_type": "limit" if "limit" in str(o.get("type")) else "market",
                      "price": dec(o.get("trigger_price")) or dec(o.get("limit_price")),
                      "size": dec(o.get("size"))} for o in activas]
        if any(e["price"] is None or e["size"] is None for e in esperadas):
            return False
        operaciones = []
        for rol, grupo, previsto in (("stop_loss", "sl", dec(i["stop"])), ("take_profit", "tp", dec(i["objetivo"]))):
            if proteccion["sl" if grupo == "sl" else "tp"]["completa"]:
                continue
            operaciones += [{"kind": "cancel", "order_id": o["id"]} for o in activas if self._rol_salida(o, i) == rol]
            operaciones.append({"kind": "place", "group": grupo, "execution_type": "market",
                                "price": previsto, "size": tamano})
        cuerpo = {"expected_position_size": tamano, "expected_orders": esperadas, "operations": operaciones}
        op = self.libro.crear_operacion(i["id"], "PROTECCION", "PUT", f"/v1/positions/{posicion['id']}/exit-orders",
                                        cuerpo, con_idempotencia=False)
        self.libro.actualizar_operacion(op["id"], estado="ENVIADA", enviada=self.reloj(), intentos=1)
        try:
            self.cliente.salidas_posicion(posicion["id"], op["cuerpo"])
            self.libro.actualizar_operacion(op["id"], estado="ACUSADA", resuelta=self.reloj())
        except (ErrorRechazo, ErrorSinEnvio, EscrituraBloqueada, DestinoNoPermitido) as error:
            self.libro.actualizar_operacion(op["id"], estado="RECHAZADA", resuelta=self.reloj(), detalle=str(error))
            return False
        except ErrorIncierto as error:
            self.libro.actualizar_operacion(op["id"], estado="INCIERTA", detalle=str(error))
        try:        # una respuesta favorable no alcanza: se confirma con las órdenes de trabajo
            ordenes = self.cliente.ordenes_activas(critico=True)
        except FALLOS_RED:
            return False
        self.ordenes = {o["id"]: o for o in ordenes if o.get("status") in ACTIVAS}
        i = self.libro.intencion(i["id"])
        for orden in list(self.ordenes.values()):
            salida = "sell" if i["lado"] == "buy" else "buy"
            # Las salidas colocadas sobre la posición no heredan parent_order_id: se reconocen por contenido.
            if (not self._rol_salida(orden, i) and orden.get("reduce_only") is True
                    and orden.get("market_id") == i["market_id"] and orden.get("side") == salida):
                precio = dec(orden.get("trigger_price")) or dec(orden.get("limit_price"))
                for campo, previsto in (("sl_order_id", dec(i["stop"])), ("tp_order_id", dec(i["objetivo"]))):
                    if precio is not None and abs(precio - previsto) <= self._tick(i):
                        i = self.libro.actualizar_intencion(i["id"], **{campo: orden["id"]})
        return self._proteccion(self.libro.intencion(i["id"]), fresco=True)["estado"] == "CONFIRMADA"

    # ── cierre de la exposición gestionada ───────────────────────────────────────────────
    def cerrar_por_modelo(self, fundamento="", ventana_t=None):
        """CERRAR de Codex. Solo cierra la posición que abrió este ejecutor."""
        with self._candado:
            i = self.libro.intencion_viva()
            if i is None or i["estado"] not in ("PARCIAL", "LLENA", "PROTEGIDA"):
                return False
            return self._cerrar(i, "MODELO", utc(ventana_t) if ventana_t is not None else None)

    def _cerrar(self, i, motivo, ventana=None):
        """`POST /positions/{id}/close`. La plataforma deriva el lado y el carácter de reducción."""
        if not getattr(self.cliente, "ESCRIBE", False) or not self.aut.reducir:
            self._emitir("EJ_EMERGENCIA", accion="ALERTA_MANUAL", intencion_id=i["id"], mercado=i["mercado"],
                         resultado="Sin sesión autorizada para cerrar. Intervención manual en la plataforma.")
            return False
        self._vincular_posicion()
        i = self.libro.intencion(i["id"])
        posicion = self.posiciones.get(i["position_id"]) if i["position_id"] else None
        if posicion is None:
            self._incidente_cierre(i, "No se identificó la posición gestionada")
            return False
        gestionado = dec(i["llenado"]) or D(0)
        tamano = dec(posicion.get("size")) or D(0)
        cuerpo = {"type": "market", "client_order_id": nuevo_id("al-c")}
        if gestionado < tamano - self._paso(i):
            cuerpo["size"] = gestionado     # nunca se cierra más de lo que abrió el ejecutor
        op = self.libro.crear_operacion(i["id"], "CIERRE", "POST", f"/v1/positions/{posicion['id']}/close",
                                        cuerpo, client_order_id=cuerpo["client_order_id"])
        self.libro.actualizar_intencion(i["id"], estado="CERRANDO", motivo=motivo)
        self._emitir("EJ_ENVIO", operacion="CIERRE", intencion_id=i["id"], client_order_id=op["client_order_id"],
                     metodo="POST", ruta=op["ruta"], mercado=i["mercado"], motivo=motivo, ventana=ventana,
                     propuesta_id=i["propuesta_id"], cantidad=cuerpo.get("size", tamano),
                     cuerpo_sha256=op["cuerpo_sha256"])
        for intento in range(1, 4):
            self.libro.actualizar_operacion(op["id"], estado="ENVIADA", enviada=self.reloj(), intentos=intento)
            try:
                orden, http = self.cliente.cerrar_posicion(posicion["id"], op["cuerpo"], op["idempotency_key"])
            except ErrorLimite as error:
                self._esperar(min(error.retry_after or 1, 5))
                continue
            except ErrorIncierto as error:
                # Un cierre es reducción: se repite con la misma clave de idempotencia.
                self.libro.actualizar_operacion(op["id"], estado="INCIERTA", detalle=str(error))
                self._esperar(1)
                continue
            except (ErrorRechazo, ErrorSinEnvio, EscrituraBloqueada, DestinoNoPermitido) as error:
                self.libro.actualizar_operacion(op["id"], estado="RECHAZADA", resuelta=self.reloj(), detalle=str(error))
                self._emitir("EJ_VETO", operacion="CIERRE", intencion_id=i["id"], mercado=i["mercado"],
                             etapa="plataforma", motivo=f"Cierre no aceptado: {error}")
                break
            self.libro.actualizar_operacion(op["id"], estado="ACUSADA", http=http, order_id=orden.get("id"),
                                            resuelta=self.reloj())
            self._emitir("EJ_ACEPTACION", operacion="CIERRE", intencion_id=i["id"],
                         client_order_id=op["client_order_id"], order_id=orden.get("id"),
                         estado_plataforma=orden.get("status"), http=http)
            return True
        # Un cierre rechazado puede deberse a que el stop o el objetivo ya cerraron la posición.
        self._agenda["cierre"] = 0
        self.conciliar("cierre no aceptado", critico=True)
        actual = self.libro.intencion(i["id"])
        if actual["estado"] == "CERRADA":
            return True
        self._incidente_cierre(actual, "La plataforma no confirmó la orden de cierre")
        return False

    def _incidente_cierre(self, i, detalle):
        self._bloquear("CIERRE_SIN_CONFIRMAR", detalle, persistente=True)
        _, nuevo = self.libro.abrir_incidente("CIERRE_SIN_CONFIRMAR", f"{i['mercado']}: {detalle}")
        if nuevo:
            self._emitir("EJ_CIERRE", estado="SIN_CONFIRMAR", intencion_id=i["id"], mercado=i["mercado"],
                         detalle=detalle, aviso="Cierre sin confirmar. Revisá la cuenta en la plataforma.")

    def _cierre_detectado(self, i, motivo=None, posicion=None):
        """La plataforma informó posición plana. Falta confirmar órdenes residuales y saldo."""
        if i["estado"] not in ("PARCIAL", "LLENA", "PROTEGIDA", "CERRANDO"):
            return
        if posicion is None and motivo is None and i["position_id"] and i["estado"] != "CERRANDO":
            try:        # la plataforma informa por qué se cerró: objetivo, stop, liquidación o cierre manual
                posicion = self.cliente.posicion(i["position_id"], critico=True)
            except FALLOS_RED:
                posicion = None
        informado = (posicion or {}).get("close_reason")
        razon = motivo or {"take_profit": "OBJETIVO", "stop_loss": "STOP", "liquidation": "LIQUIDACION",
                           "system": "SISTEMA", "reversal": "REVERSION_EXTERNA"}.get(informado)
        if razon is None and informado == "user" and i["estado"] != "CERRANDO":
            razon = "CIERRE_MANUAL_EXTERNO"     # alguien cerró en la plataforma: se registra, no se disimula
        if i["estado"] != "CERRANDO" or razon:
            i = self.libro.actualizar_intencion(i["id"], estado="CERRANDO", motivo=razon or i["motivo"] or "PLATAFORMA")
        if i["position_id"]:
            self.posiciones.pop(i["position_id"], None)
        self._agenda["cierre"] = 0
        self._confirmar_cierre(i)

    def _confirmar_cierre(self, i, conciliado=False):
        """Cierre confirmado: posición cero, sin órdenes propias residuales y saldo leído de la plataforma."""
        if i is None or i["estado"] != "CERRANDO":
            return False
        if not conciliado:
            if not self._toca("cierre", 3):
                return False
            try:
                cuenta = self.cliente.cuenta_detalle(critico=True)
                ordenes = self.cliente.ordenes_activas(critico=True)
                posiciones = self.cliente.posiciones(critico=True)
            except FALLOS_RED:
                return False
            self._fusionar_cuenta(cuenta)
            self.ordenes = {o["id"]: o for o in ordenes if o.get("status") in ACTIVAS}
            self.posiciones = {p["id"]: p for p in posiciones}
            self.ultima_sync = self.reloj()
        abierta = [p for p in self.posiciones.values()
                   if p["id"] == i["position_id"] or (not i["position_id"] and p.get("market_id") == i["market_id"])]
        if abierta:
            return False                # sigue habiendo exposición: no se afirma el cierre
        propias = self._cids_propios(i)
        residuales = [o for o in self.ordenes.values()
                      if self._es_entrada(o, i) or self._rol_salida(o, i) or o.get("client_order_id") in propias]
        if residuales:
            if self.aut.reducir and getattr(self.cliente, "ESCRIBE", False):
                for orden in residuales:        # una por una y solo las propias: nunca una cancelación masiva
                    op = self.libro.crear_operacion(i["id"], "CANCELACION", "DELETE", f"/v1/orders/{orden['id']}",
                                                    None, con_idempotencia=False)
                    try:
                        self.cliente.cancelar_orden(orden["id"])
                        self.libro.actualizar_operacion(op["id"], estado="ACUSADA", resuelta=self.reloj())
                    except (FALLOS_RED + (EscrituraBloqueada,)) as error:
                        self.libro.actualizar_operacion(op["id"], estado="RECHAZADA", detalle=str(error))
            return False                # se confirma en la próxima lectura
        saldo, previo = self._saldo(), dec(i["saldo_previo"])
        pnl = saldo - previo if saldo is not None and previo is not None else None
        i = self.libro.actualizar_intencion(i["id"], estado="CERRADA", pnl_neto=pnl)
        self.libro.cerrar_propuesta(i["propuesta_id"], "CERRADA", i["motivo"])
        self._ver_cuenta()
        eq = self.eq_ref()
        resumen = self.control.tras_cierre(pnl, eq) if pnl is not None and eq is not None else None
        self.libro.cerrar_incidente("CIERRE_SIN_CONFIRMAR", "Cierre confirmado por la plataforma")
        self._desbloquear("CIERRE_SIN_CONFIRMAR")
        self.libro.cerrar_incidente("EXPOSICION_SIN_PROTECCION", "La exposición se cerró")
        self._emitir("EJ_CIERRE", estado="CONFIRMADO", propuesta_id=i["propuesta_id"], intencion_id=i["id"],
                     order_id=i["order_id"], mercado=i["mercado"], motivo=i["motivo"], pnl_neto=pnl, saldo=saldo,
                     equity_referencia=eq, racha=resumen["racha"] if resumen else None,
                     nota="PnL neto por diferencia de saldo informado por la plataforma. Incluye comisiones y swap.")
        self._evaluar()
        self._estado_periodico(forzar=True)
        return True

    # ── controles del operador ───────────────────────────────────────────────────────────
    def pausar_entradas(self, origen="operador"):
        """Impide nuevas aperturas y cancela las entradas pendientes propias. Mantiene la vigilancia."""
        with self._candado:
            self._bloquear("PAUSA_OPERADOR", f"Pausa pedida por {origen}", persistente=True)
            i = self.libro.intencion_viva()
            cancelada = None
            if i and i["estado"] in ("ENVIADA", "INCIERTA", "ACEPTADA"):
                cancelada = self._cancelar_entrada(i)
            self._emitir("EJ_OPERADOR", accion="PAUSAR_ENTRADAS", origen=origen,
                         resultado="Entradas pausadas. Vigilancia y protecciones activas.",
                         entrada_pendiente=cancelada)
            self._estado_periodico(forzar=True)
            return True

    def _cancelar_entrada(self, i):
        """Cancela la entrada propia y confirma su estado final. Cancelar no prueba que no hubo fill."""
        if not i["order_id"]:
            self._agenda["incierta"] = 0
            self._resolver_incierta(i)
            i = self.libro.intencion(i["id"])
            if not i["order_id"]:
                return "sin identificar: sigue bloqueada hasta conciliar"
        if not self.aut.reducir or not getattr(self.cliente, "ESCRIBE", False):
            return "sin sesión autorizada para cancelar"
        op = self.libro.crear_operacion(i["id"], "CANCELACION", "DELETE", f"/v1/orders/{i['order_id']}", None,
                                        con_idempotencia=False)
        self.libro.actualizar_operacion(op["id"], estado="ENVIADA", enviada=self.reloj(), intentos=1)
        self._emitir("EJ_ENVIO", operacion="CANCELACION", intencion_id=i["id"], order_id=i["order_id"],
                     metodo="DELETE", ruta=op["ruta"], mercado=i["mercado"])
        try:
            self.cliente.cancelar_orden(i["order_id"])
            self.libro.actualizar_operacion(op["id"], estado="ACUSADA", resuelta=self.reloj())
        except (ErrorRechazo, ErrorSinEnvio, EscrituraBloqueada, DestinoNoPermitido) as error:
            self.libro.actualizar_operacion(op["id"], estado="RECHAZADA", resuelta=self.reloj(), detalle=str(error))
        except ErrorIncierto as error:
            self.libro.actualizar_operacion(op["id"], estado="INCIERTA", detalle=str(error))
        # La cancelación puede coincidir con un fill: manda el estado final de la plataforma.
        self.conciliar("cancelación de entrada", critico=True)
        i = self.libro.intencion(i["id"])
        if i["estado"] == "ACEPTADA":
            self._consultar_orden(i)
            i = self.libro.intencion(i["id"])
        return i["estado"]

    def cerrar_y_bloquear(self, entorno, cuenta, origen="operador", intentos=6):
        """Bloquea entradas, cancela entradas propias y cierra solo la exposición gestionada."""
        with self._candado:
            if entorno != self.libro.entorno or cuenta != self.libro.cuenta:
                raise EscrituraBloqueada("La confirmación no coincide con el entorno y la cuenta de esta sesión")
            self._bloquear("CIERRE_Y_BLOQUEO", f"Cierre y bloqueo pedido por {origen}", persistente=True)
            self._emitir("EJ_OPERADOR", accion="CERRAR_Y_BLOQUEAR", origen=origen, resultado="En curso")
            i = self.libro.intencion_viva()
            if i and i["estado"] in ("ENVIADA", "INCIERTA", "ACEPTADA"):
                self._cancelar_entrada(i)
            elif self.flujo_ok is not True:
                self.conciliar("cierre y bloqueo", critico=True)     # sin flujo al día: fills en tránsito por REST
            i = self.libro.intencion_viva()
            if i and i["estado"] in ("PARCIAL", "LLENA", "PROTEGIDA"):
                # Las protecciones siguen puestas hasta que la plataforma informe posición cero.
                self._cerrar(i, "OPERADOR")
        for _ in range(intentos):
            if self.libro.intencion_viva() is None:
                break
            self._esperar(1)            # sin el candado: la vigilancia sigue procesando el flujo de cuenta
            with self._candado:
                i = self.libro.intencion_viva()
                if i is None:
                    break
                if i["estado"] == "CERRANDO":
                    self._agenda["cierre"] = 0
                    self._confirmar_cierre(i)                        # cuenta, órdenes y posiciones
                else:
                    self.conciliar("cierre y bloqueo", critico=True)
        with self._candado:
            i = self.libro.intencion_viva()
            if i is None and not self._detectar_externos_propios():
                resultado = "CIERRE_CONFIRMADO"
            else:
                resultado = "CIERRE_SIN_CONFIRMAR"
                if i:
                    self._incidente_cierre(i, "No se confirmó posición cero y ausencia de órdenes propias")
            self._emitir("EJ_OPERADOR", accion="CERRAR_Y_BLOQUEAR", origen=origen, resultado=resultado,
                         pendiente=bool(i) or None)
            self._estado_periodico(forzar=True)
            return resultado

    def _detectar_externos_propios(self):
        """Órdenes de trabajo que el ejecutor originó y siguen vivas sin intención abierta."""
        ultima = self.libro.ultima_intencion()
        if not ultima:
            return []
        propias = self._cids_propios(ultima)
        return [o for o in self.ordenes.values()
                if self._es_entrada(o, ultima) or self._rol_salida(o, ultima) or o.get("client_order_id") in propias]

    def levantar(self, causas, origen="operador"):
        """El operador levanta bloqueos persistentes. Nunca arma Live ni toca incidentes abiertos."""
        with self._candado:
            levantadas = []
            for causa in causas:
                if causa in DEL_OPERADOR and causa in self.libro.bloqueos():
                    if causa in ("INCIDENTE_PROTECCION", "CIERRE_SIN_CONFIRMAR") and self.libro.intencion_viva():
                        continue        # con exposición viva el incidente no se da por cerrado
                    self._desbloquear(causa)
                    levantadas.append(causa)
                    if causa == "CORTE_INTERNO":
                        self.libro.guardar_riesgo(corte=0)
            self._emitir("EJ_OPERADOR", accion="REANUDAR", origen=origen, resultado=", ".join(levantadas) or "nada")
            self._evaluar()
            self._estado_periodico(forzar=True)
            return levantadas

    def sin_modelo(self, motivo):
        """Codex no responde o agotó su cupo: no hay entradas nuevas y la vigilancia sigue."""
        with self._candado:
            if self._bloquear("SIN_MODELO", motivo, persistente=False):
                self._emitir("EJ_MODELO", estado="NO_DISPONIBLE", motivo=motivo,
                             nota="Sin entradas nuevas. La vigilancia y las protecciones siguen activas.")

    def _mandos(self):
        for mando in self.libro.mandos_pendientes():
            try:
                if mando["accion"] == "PAUSAR_ENTRADAS":
                    self.pausar_entradas("consola de operador")
                    resultado = "Entradas pausadas"
                elif mando["accion"] == "CERRAR_Y_BLOQUEAR":
                    entorno, _, cuenta = (mando["detalle"] or "").partition("|")
                    resultado = self.cerrar_y_bloquear(entorno, cuenta, "consola de operador")
                elif mando["accion"] == "REANUDAR":
                    resultado = "Levantados: " + (", ".join(self.levantar(
                        [c for c in (mando["detalle"] or "").split(",") if c], "consola de operador")) or "nada")
                else:
                    resultado = "Mando desconocido"
            except ErrorEjecucion as error:
                resultado = f"No ejecutado: {error}"
            self.libro.resolver_mando(mando["id"], resultado)

    # ── eventos del flujo de cuenta ──────────────────────────────────────────────────────
    def al_snapshot(self, snapshot):
        with self._candado:
            self._fusionar_cuenta(snapshot.get("account") or {}, de_flujo=True)
            self._politica_de_cuenta()
            self._aplicar_estado(snapshot.get("orders") or [], snapshot.get("positions") or [])
            self.ultima_sync = self.reloj()
            ultimo = (snapshot.get("latest_fill") or {}).get("id")
            al_dia = True
            if ultimo and not self.libro.fill_visto(ultimo):
                try:
                    self._recuperar_fills(critico=True)
                    self._aplicar_estado(list(self.ordenes.values()), list(self.posiciones.values()))
                    al_dia = self.libro.fill_visto(ultimo)
                except FALLOS_RED:
                    al_dia = False
            self._evaluar()
            return al_dia

    def _politica_de_cuenta(self):
        parcial = (self.cuenta or {}).get("trading_policy")
        if isinstance(parcial, dict) and self.politica is not None:
            self.politica = {**self.politica, **parcial}

    def al_orden(self, evento, orden, replay=False):
        with self._candado:
            self.ultima_sync = self.reloj()
            self._ver_orden(orden, evento)
            self._detectar_externos()
            self._revisar_proteccion()

    def al_fill(self, fill, replay=False):
        with self._candado:
            self.ultima_sync = self.reloj()
            self._procesar_fill(self._fill_de_flujo(fill), origen="replay" if replay else "flujo")
            self._revisar_proteccion()

    def al_posicion(self, evento, posicion, replay=False):
        with self._candado:
            self.ultima_sync = self.reloj()
            i = self.libro.intencion_viva()
            if evento == "closed" or posicion.get("status") == "closed":
                self.posiciones.pop(posicion.get("id"), None)
                if i and (posicion.get("id") == i["position_id"]
                          or (not i["position_id"] and posicion.get("market_id") == i["market_id"]
                              and i["estado"] in ("PARCIAL", "LLENA", "PROTEGIDA", "CERRANDO"))):
                    self._cierre_detectado(i, posicion=posicion)
                return
            self.posiciones[posicion["id"]] = posicion
            self._vincular_posicion()
            self._verificar_tamano()
            self._detectar_externos()
            self._revisar_proteccion()      # cualquier cambio en la posición vuelve a exigir cobertura completa

    def al_cuenta(self, cuenta, cambios=()):
        with self._candado:
            self.ultima_sync = self.reloj()
            self._fusionar_cuenta(cuenta, de_flujo=True)
            self._politica_de_cuenta()
            self._ver_cuenta()
            self._evaluar()

    def al_flujo(self, ok, causa=""):
        with self._candado:
            cambio = self.flujo_ok is not ok
            self.flujo_ok, self.flujo_causa = ok, causa
            if cambio:
                self._emitir("EJ_FLUJO", estado="AL_DIA" if ok else "SIN_COHERENCIA", causa=causa or None)
            self._evaluar()

    def al_marca(self, mercado, precio):
        """Estimación de equity con el último precio de marca. No reemplaza la lectura de la plataforma."""
        with self._candado:
            i = self.libro.intencion_viva()
            saldo, precio = self._saldo(), dec(precio)
            if (i is None or i["mercado"] != mercado or i["estado"] not in ("PARCIAL", "LLENA", "PROTEGIDA")
                    or saldo is None or precio is None or dec(i["precio_medio"]) is None):
                return None
            signo = 1 if i["lado"] == "buy" else -1
            self.eq_estimada = saldo + signo * dec(i["llenado"]) * (precio - dec(i["precio_medio"]))
            estimada = self.eq_estimada
            if self.modo == SANDBOX:
                partida = dec(self.libro.riesgo()["punto_partida"])
                estimada = None if partida is None else INICIO + estimada - partida
            if self.control.vigilar(estimada):
                self._agenda["riesgo"] = 0      # la estimación pide una lectura confirmada ya
                self._control_de_riesgo(critico=True)
            return self.eq_estimada

    # ── ciclo de vigilancia ──────────────────────────────────────────────────────────────
    def _control_de_riesgo(self, critico=False):
        i = self.libro.intencion_viva()
        if i is None or i["estado"] not in ("PARCIAL", "LLENA", "PROTEGIDA"):
            return
        if not self._toca("riesgo", self.cfg.control_riesgo_s):
            return
        try:
            self._fusionar_cuenta(self.cliente.cuenta_detalle(critico))
        except FALLOS_RED:
            return
        self._ver_cuenta()
        motivo = self.control.vigilar(self.eq_ref())
        if motivo:
            self.control.marcar(motivo)
            self._emitir("EJ_RIESGO", motivo=motivo, equity_referencia=self.eq_ref(),
                         nota="Corte interno con equity informada por la plataforma")
            self._cerrar(i, motivo)
        self._evaluar()

    def tick(self):
        """Un paso de vigilancia. Lo llama una tarea independiente de Codex, del escáner y del panel."""
        with self._candado:
            self._mandos()
            if self._dia_utc():
                self._evaluar()
            i = self.libro.intencion_viva()
            if i:
                if i["estado"] in ("ENVIADA", "INCIERTA"):
                    self._resolver_incierta(i)
                elif i["estado"] == "ACEPTADA" and self.reloj() - i["actualizada"] > 45 and self._toca("orden", 15):
                    self._consultar_orden(i)
                elif i["estado"] in ("PARCIAL", "LLENA", "PROTEGIDA"):
                    self._revisar_proteccion()
                    self._control_de_riesgo()
                elif i["estado"] == "CERRANDO":
                    self._confirmar_cierre(i)
            else:
                self._residuales()
            self._estado_periodico()

    # ── estado para el diario, el panel y la consola ─────────────────────────────────────
    def estado(self):
        with self._candado:
            i = self.libro.intencion_viva()
            causas = sorted(self.libro.bloqueos())
            if self.modo == LIVE_READ_ONLY:
                rotulo = "OBSERVANDO"
            elif causas:
                rotulo = "BLOQUEADO"
            else:
                rotulo = "ARMADO" if self.aut.abrir else "DESARMADO"
            eq, eq_plataforma = self.eq_ref(), self._equity()
            posicion = cobertura = pendiente = None
            if i:
                if i["estado"] in ("ENVIADA", "INCIERTA", "ACEPTADA"):
                    pendiente = dict(intencion_id=i["id"], client_order_id=i["client_order_id"],
                                     order_id=i["order_id"], estado=i["estado"], mercado=i["mercado"])
                if (dec(i["llenado"]) or D(0)) > 0 and i["estado"] != "CERRADA":
                    p = self._proteccion(i)
                    real = self.posiciones.get(i["position_id"]) if i["position_id"] else None
                    posicion = dict(mercado=i["mercado"], lado="LONG" if i["lado"] == "buy" else "SHORT",
                                    cantidad=p["tamano"], entrada=i["precio_medio"], estado=i["estado"],
                                    conciliada=real is not None, position_id=i["position_id"])
                    cobertura = dict(estado=p["estado"], completa=p["estado"] == "CONFIRMADA", sl=p["sl"], tp=p["tp"])
            con_posicion = bool(self.posiciones)
            riesgo = (self.cuenta or {}).get("risk") or {}
            origen = ("plataforma" if not con_posicion or (riesgo.get("equity") is not None and eq_plataforma == dec(
                riesgo.get("equity"))) else "estimada con el último precio de marca")
            return dict(
                estado=rotulo, autorizacion=self.aut.describir(), causas=causas,
                ultima_sync=utc(self.ultima_sync) if self.ultima_sync else None,
                nivel=self.nivel, meta=self.meta, equity=eq, equity_origen=origen if eq is not None else None,
                margen_piso=eq - PISO if eq is not None else None,
                cuenta_prueba=dict(equity=eq_plataforma, saldo=self._saldo(),
                                   saldo_inicial=dec((self.cuenta or {}).get("starting_balance")))
                if self.modo == SANDBOX else None,
                riesgo=self.control.estado(), orden_pendiente=pendiente, posicion=posicion, cobertura=cobertura,
                incidentes=[x["clase"] for x in self.libro.incidentes()],
                flujo=None if self.flujo_ok is None else ("AL_DIA" if self.flujo_ok else "SIN_COHERENCIA"))

    def _estado_periodico(self, forzar=False):
        estado = self.estado()
        clave = repr({k: v for k, v in estado.items() if k not in ("ultima_sync",)})
        # `forzar` pide evaluar ya; no repite un estado idéntico al último escrito.
        if clave != self._ultimo_estado or self.reloj() - self._estado_t >= 60:
            self._ultimo_estado, self._estado_t = clave, self.reloj()
            self._emitir("EJ_ESTADO", **estado)

    def informe_final(self):
        """Al terminar: qué posición u orden queda viva. Las protecciones no se tocan."""
        with self._candado:
            i = self.libro.intencion_viva()
            estado = self.estado()
            causas = [c for c in estado["causas"] if c != "FLUJO"]      # el flujo lo cerró esta misma sesión
            rotulo = estado["estado"] if estado["estado"] == "OBSERVANDO" else (
                "BLOQUEADO" if causas else ("ARMADO" if self.aut.abrir else "DESARMADO"))
            self._emitir("EJ_FIN_SESION", estado=rotulo, posicion=estado["posicion"],
                         orden_pendiente=estado["orden_pendiente"],
                         cobertura=estado["cobertura"], causas=causas, incidentes=estado["incidentes"],
                         nota=("Queda exposición o una orden pendiente en la plataforma. Las protecciones nativas "
                               "siguen puestas. Usá la consola de operador para cerrar.") if i else
                              "Sin exposición ni órdenes propias pendientes.")
            # Los bloqueos que dependen del estado en vivo no describen nada con el proceso cerrado.
            self.libro.limpiar_transitorios()
            return _plano(estado)
