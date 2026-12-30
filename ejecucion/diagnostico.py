"""Diagnóstico previo sin escritura. Solo usa lecturas (GET) de la API documentada.

Muestra entorno, cuenta enmascarada, nivel, vencimiento, equity, piso, margen,
permisos verificables, conectividad, reglas activas, posiciones, órdenes
pendientes y protecciones. Cualquier ambigüedad sobre la cuenta o el nivel,
actividad externa sin conciliar o dato crítico ausente bloquea las entradas.

Lo que la API no permite comprobar queda dicho como limitación, sin simularlo:
no informa el nivel de acceso de la clave, la lista de cuentas de la clave, el
nivel de la escalera Ascent ni la fecha de vencimiento del nivel.
"""
from decimal import Decimal as D

from motor import INICIO, PISO, leer_fecha

from .errores import ErrorEjecucion
from .formato import dec, utc
from .modos import LIVE, LIVE_READ_ONLY, SANDBOX
from .riesgo import DIAS_POR_NIVEL, NIVEL_OBJETIVO, SANDBOX_INICIO, meta_de, nivel_por_meta
from .secretos import enmascarar, redactar

LIMITACIONES = (
    "La API no informa si la clave es Read Only o Read And Trade. No se prueba con una orden: "
    "en LIVE_READ_ONLY las escrituras quedan bloqueadas por este programa.",
    "La API no informa la lista de cuentas de la clave. Se comprueba cuántas cuentas ve: en Live debe ser "
    "exactamente una (Selected Accounts). Si tu usuario tiene una sola cuenta, una clave All Accounts se ve igual.",
    "La API no informa el nivel de Ascent ni el vencimiento. El nivel se infiere de la meta de ganancia y debe "
    "coincidir con el que declarás. El vencimiento lo declarás vos y no se puede contrastar.",
)


def diagnosticar(cliente, config, modo, reloj, propias=None, con_calendario=True):
    """Devuelve un informe en forma de diccionario. No lanza por fallas de red: las anota."""
    propias = propias or {}
    d = dict(modo=modo, entorno=cliente.entorno.nombre, host=cliente.entorno.host, hora_utc=utc(reloj()),
             conectividad=[], cuenta=None, cuentas_visibles=None, nivel_inferido=None,
             nivel_declarado=config.nivel_declarado, vence_declarado=config.vence_declarado_utc,
             estado_cuenta=None, etapa=None, saldo=None, saldo_inicial=None, equity=None, piso=None,
             margen_piso=None, meta=None, permisos=[], reglas={}, posiciones=[], ordenes=[], protecciones=[],
             restricciones=[], noticias=[], bloqueos=[], avisos=[], discrepancias=[],
             limitaciones=list(LIMITACIONES), referencia_ascent=None)
    bloqueos, avisos = d["bloqueos"], d["avisos"]

    def paso(nombre, funcion):
        try:
            valor = funcion()
            d["conectividad"].append(f"{nombre}: OK")
            return valor
        except ErrorEjecucion as error:
            d["conectividad"].append(f"{nombre}: FALLÓ ({redactar(str(error))[:120]})")
            bloqueos.append(f"No se pudo leer {nombre}. Falta información crítica.")
            return None

    info = paso("entorno (GET /v1, sin clave)", cliente.verificar_entorno)
    if info is None:
        return d
    d["permisos"].append(f"Prefijo de clave {cliente.entorno.prefijo}… correcto para {cliente.entorno.nombre}")
    d["permisos"].append(f"El host informa el entorno «{info.get('environment')}»")
    cuentas = paso("cuentas (GET /v1/accounts)", cliente.cuentas)
    if cuentas is None:
        return d
    d["cuentas_visibles"] = len(cuentas)
    d["permisos"].append(f"La clave ve {len(cuentas)} cuenta(s) no archivada(s)")
    permitida = config.cuenta_permitida
    elegida = next((c for c in cuentas if c.get("id") == permitida), None)
    if elegida is None:
        bloqueos.append("La cuenta permitida de la configuración no está al alcance de esta clave.")
        return d
    if modo in (LIVE, LIVE_READ_ONLY) and len(cuentas) != 1:
        bloqueos.append(f"La clave ve {len(cuentas)} cuentas. En Live debe estar restringida a una sola "
                        "cuenta Ascent con Selected Accounts.")
    cliente.fijar_cuenta(permitida)
    d["cuenta"] = enmascarar(permitida)
    d["nombre_cuenta"] = str(elegida.get("display_name") or elegida.get("name") or "")[:60]

    cuenta = paso("riesgo de la cuenta", cliente.cuenta_detalle)
    politica = paso("política de trading", cliente.politica)
    copias = paso("grupos de copia", cliente.copias)
    posiciones = paso("posiciones abiertas", cliente.posiciones)
    ordenes = paso("órdenes de trabajo", cliente.ordenes_activas)
    lockouts = paso("bloqueos del trader", cliente.bloqueos_trader)

    if cuenta:
        riesgo = cuenta.get("risk") or {}
        saldo, inicial = dec(cuenta.get("balance")), dec(cuenta.get("starting_balance"))
        equity, piso = dec(riesgo.get("equity")), dec(riesgo.get("max_drawdown_floor"))
        restante = dec(riesgo.get("remaining_profit"))
        meta = saldo + restante if saldo is not None and restante is not None else None
        d.update(estado_cuenta=cuenta.get("status"), etapa=cuenta.get("stage"), saldo=saldo,
                 saldo_inicial=inicial, equity=equity, piso=piso, meta=meta,
                 margen_piso=equity - piso if equity is not None and piso is not None else None)
        if cuenta.get("status") != "active":
            bloqueos.append(f"La cuenta no está activa (estado {cuenta.get('status')}).")
        if equity is None or riesgo.get("marks_complete") is False:
            bloqueos.append("La plataforma no informó la equity completa (faltan precios de marca).")
        if modo == SANDBOX:
            d["referencia_ascent"] = dict(
                inicio=INICIO, piso=PISO, nivel=config.nivel_declarado or 1,
                meta=meta_de(config.nivel_declarado or 1),
                nota="El tamaño se calcula sobre USD 5.000 y no escala con el saldo de la cuenta de prueba.")
            if inicial != INICIO:
                d["discrepancias"].append(f"Saldo inicial de la cuenta de prueba {inicial}; Ascent parte de {INICIO}.")
            if piso is not None and inicial is not None and piso != inicial - (INICIO - PISO):
                d["discrepancias"].append(f"Piso de la cuenta de prueba {piso}; Ascent usa un piso estático "
                                          f"de USD {INICIO - PISO} bajo el inicio.")
            if riesgo.get("daily_loss_floor") is not None:
                d["discrepancias"].append("La cuenta de prueba tiene límite de pérdida diaria; Ascent no lo publica.")
            if meta is not None and inicial is not None:
                d["discrepancias"].append(f"Meta de la cuenta de prueba {meta}; no corresponde a un nivel de Ascent.")
            if inicial != SANDBOX_INICIO:
                avisos.append("El Sandbox estándar parte de USD 100.000. Esta cuenta informa otro saldo inicial.")
        else:
            d["nivel_inferido"] = nivel_por_meta(meta) if inicial == INICIO else None
            if inicial != INICIO:
                bloqueos.append(f"El saldo inicial es {inicial} y Ascent publica {INICIO}. Cuenta ambigua.")
            if piso != PISO:
                bloqueos.append(f"El piso informado es {piso} y Ascent publica {PISO}.")
            if riesgo.get("daily_loss_floor") is not None:
                bloqueos.append("La cuenta informa un límite de pérdida diaria que Ascent no publica.")
            if d["nivel_inferido"] is None:
                bloqueos.append(f"La meta informada ({meta}) no corresponde a ningún nivel de Ascent. Nivel incierto.")
            elif config.nivel_declarado != d["nivel_inferido"]:
                bloqueos.append(f"El nivel inferido es {d['nivel_inferido']} y el declarado es "
                                f"{config.nivel_declarado}. Deben coincidir.")
            if d["nivel_inferido"] == NIVEL_OBJETIVO and equity is not None and meta is not None and equity >= meta:
                avisos.append("Meta del nivel 4 alcanzada. Revisá en la plataforma la decisión de cobro.")
            if config.vence_declarado_utc is None:
                bloqueos.append("Falta declarar el vencimiento del nivel (vence_declarado_utc). "
                                f"Cada nivel dura {DIAS_POR_NIVEL} días y la API no informa la fecha.")
            elif reloj() >= leer_fecha(config.vence_declarado_utc):
                bloqueos.append("El vencimiento declarado del nivel ya pasó.")

    if politica:
        limites = politica.get("limits") or {}
        d["reglas"] = {k: limites.get(k) for k in ("max_open_positions", "max_position_value_usd",
                                                   "min_order_notional_usd", "max_resting_orders",
                                                   "trades_per_minute", "trades_per_hour", "order_cooldown_ms")}
        d["reglas"]["deslizamiento_maximo_pb"] = (politica.get("slippage_tolerance_bps") or {}).get(
            "market_order_maximum_by_provider")
        for campo, texto in (("manual_trading_blocked", "La plataforma bloquea instrucciones manuales o de API"),
                             ("opening_exposure_restricted", "Hay restricción para abrir exposición"),
                             ("payout_pending", "Hay un pago pendiente"),
                             ("copy_follower_locked", "La cuenta está bloqueada como seguidora de copia"),
                             ("copy_scope_blocked", "El alcance de copia bloquea la operación")):
            if politica.get(campo):
                d["restricciones"].append(texto)
                bloqueos.append(texto + ".")
        if politica.get("restriction"):
            bloqueos.append("La cuenta está en modo de solo reducción.")
        if politica.get("copy_stop"):
            bloqueos.append("Hay una detención de copia registrada en la cuenta.")
        alto = politica.get("trading_halt") or {}
        if alto.get("platform"):
            bloqueos.append("La plataforma detuvo la negociación.")
        if alto.get("categories"):
            avisos.append("Categorías detenidas: " + ", ".join(map(str, alto["categories"])))
        if (politica.get("competition") or {}).get("opening_exposure_restricted"):
            bloqueos.append("Una competencia restringe abrir exposición.")
        for regla in politica.get("account_rules") or []:
            d["restricciones"].append(f"Regla de cuenta: {regla.get('id')}")

    if copias is not None:
        activos = [c for c in copias if (c.get("enabled") or c.get("stop_cleanup_pending"))
                   and (c.get("source_account_id") == permitida
                        or any(t.get("account_id") == permitida for t in c.get("targets") or []))]
        if activos:
            bloqueos.append("La cuenta participa en un grupo de copia habilitado. Con copia activa no se abre.")
        avisos.append("Solo se ven los grupos de copia cuyos miembros están todos al alcance de esta clave.")
    for fila in lockouts or []:
        if fila.get("account_id") == permitida and fila.get("trader_lockout"):
            bloqueos.append("Hay un bloqueo del trader activo en la cuenta.")

    for p in posiciones or []:
        mia = p.get("id") == propias.get("position_id")
        d["posiciones"].append(dict(mercado=p.get("market_id"), lado=p.get("side"), cantidad=dec(p.get("size")),
                                    entrada=dec(p.get("entry_price")), gestionada=mia))
        salidas = [o for o in ordenes or [] if o.get("reduce_only") and o.get("market_id") == p.get("market_id")]
        sl = sum((dec(o.get("size")) or D(0) for o in salidas if o.get("bracket_role") == "stop_loss"), D(0))
        tp = sum((dec(o.get("size")) or D(0) for o in salidas if o.get("bracket_role") == "take_profit"), D(0))
        tam = dec(p.get("size")) or D(0)
        d["protecciones"].append(dict(mercado=p.get("market_id"), stop=sl, objetivo=tp, cantidad=tam,
                                      completa=sl == tam and tp == tam))
        if not mia:
            bloqueos.append(f"Hay una posición en {p.get('market_id')} que este ejecutor no abrió. "
                            "Actividad externa sin conciliar.")
    cids = propias.get("client_order_ids") or set()
    for o in ordenes or []:
        mia = (o.get("client_order_id") in cids or o.get("id") in propias.get("order_ids", set())
               or (o.get("parent_order_id") and o.get("parent_order_id") in propias.get("order_ids", set())))
        d["ordenes"].append(dict(mercado=o.get("market_id"), tipo=o.get("type"), lado=o.get("side"),
                                 cantidad=dec(o.get("size")), estado=o.get("status"),
                                 rol=o.get("bracket_role"), propia=bool(mia)))
        if not mia and not o.get("reduce_only"):
            bloqueos.append(f"Hay una orden pendiente en {o.get('market_id')} que este ejecutor no creó.")

    if con_calendario and cuenta:
        calendario = paso("calendario económico", cliente.calendario)
        ahora = reloj() * 1000
        for evento in (calendario or {}).get("events") or []:
            inicio, fin = evento.get("window_start"), evento.get("window_end")
            if not evento.get("payout_restricted") or not isinstance(inicio, (int, D)) or not isinstance(fin, (int, D)):
                continue
            if inicio <= ahora < fin:
                texto = f"Ventana de noticias restringida en curso: {str(evento.get('title'))[:60]}"
                d["noticias"].append(texto)
                if d["etapa"] == "funded":
                    bloqueos.append(texto)
                else:
                    avisos.append(texto + ". En evaluación la plataforma no publica restricción; se informa.")
            elif 0 <= inicio - ahora <= 30 * 60 * 1000:
                d["noticias"].append(f"Ventana de noticias en menos de 30 minutos: {str(evento.get('title'))[:60]}")
        if not d["noticias"]:
            d["noticias"].append("Sin ventanas de noticias restringidas en curso ni en los próximos 30 minutos.")
    return d


def _usd(valor):
    return "sin dato" if valor is None else f"USD {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def texto(d):
    """Informe legible para la consola. Sin identificadores completos ni claves."""
    lineas = ["", f"DIAGNÓSTICO PREVIO · {d['modo']} · sin escritura · {d['hora_utc']}",
              f"Entorno            {d['entorno']} ({d['host']})",
              f"Cuenta             {d['cuenta'] or 'sin identificar'}  ·  cuentas visibles: {d['cuentas_visibles']}",
              f"Estado             {d['estado_cuenta'] or 'sin dato'}  ·  etapa {d['etapa'] or 'sin dato'}"]
    if d["modo"] == SANDBOX:
        lineas.append(f"Cuenta de prueba   saldo {_usd(d['saldo'])}  ·  equity {_usd(d['equity'])}  ·  "
                      f"inicial {_usd(d['saldo_inicial'])}  ·  piso {_usd(d['piso'])}")
        r = d["referencia_ascent"]
        if r:
            lineas.append(f"Referencia Ascent  inicio {_usd(r['inicio'])}  ·  piso {_usd(r['piso'])}  ·  "
                          f"nivel {r['nivel']}  ·  meta {_usd(r['meta'])}")
            lineas.append(f"                   {r['nota']}")
    else:
        lineas.append(f"Nivel              inferido {d['nivel_inferido']}  ·  declarado {d['nivel_declarado']}")
        lineas.append(f"Vencimiento        {d['vence_declarado'] or 'sin declarar'} (declarado; la API no lo informa)")
        lineas.append(f"Equity             {_usd(d['equity'])}  ·  saldo {_usd(d['saldo'])}  ·  meta {_usd(d['meta'])}")
        lineas.append(f"Piso               {_usd(d['piso'])}  ·  margen al piso {_usd(d['margen_piso'])}")
    lineas.append("Permisos verificables")
    lineas += [f"  · {p}" for p in d["permisos"]]
    lineas.append("Conectividad")
    lineas += [f"  · {c}" for c in d["conectividad"]]
    if d["reglas"]:
        lineas.append("Reglas activas     " + "  ·  ".join(f"{k}={v}" for k, v in d["reglas"].items() if v is not None))
    lineas.append(f"Posiciones         {len(d['posiciones'])}")
    for p, c in zip(d["posiciones"], d["protecciones"]):
        lineas.append(f"  · {p['mercado']} {p['lado']} {p['cantidad']} a {p['entrada']}  ·  "
                      f"{'gestionada' if p['gestionada'] else 'AJENA'}  ·  stop {c['stop']}  objetivo {c['objetivo']}  "
                      f"·  cobertura {'completa' if c['completa'] else 'INCOMPLETA'}")
    lineas.append(f"Órdenes pendientes {len(d['ordenes'])}")
    for o in d["ordenes"]:
        lineas.append(f"  · {o['mercado']} {o['tipo']} {o['lado']} {o['cantidad']} {o['estado']}"
                      f"{' · ' + o['rol'] if o['rol'] else ''}  ·  {'propia' if o['propia'] else 'AJENA'}")
    for titulo, clave in (("Restricciones", "restricciones"), ("Noticias", "noticias"),
                          ("Discrepancias con el plan Ascent", "discrepancias"), ("Avisos", "avisos")):
        if d[clave]:
            lineas.append(titulo)
            lineas += [f"  · {x}" for x in d[clave]]
    lineas.append("Limitaciones de la comprobación")
    lineas += [f"  · {x}" for x in d["limitaciones"]]
    if d["bloqueos"]:
        lineas.append("ENTRADAS BLOQUEADAS")
        lineas += [f"  ! {x}" for x in dict.fromkeys(d["bloqueos"])]
    else:
        lineas.append("Sin bloqueos en el diagnóstico. Esto no arma nada: solo describe el estado.")
    return "\n".join(lineas)
