"""Consola de operador local de AscentLab 0.4.

Corre en una terminal de esta PC, sin servidor y sin puerto: no hay controles
operativos en la red. Pausar entradas y Cerrar y bloquear funcionan aunque el
panel esté cerrado o roto. Las claves se piden con entrada oculta y no se guardan.

    EJECUCION.cmd                       menú
    python -B -m ejecucion.consola --estado
    python -B -m ejecucion.consola --pausar
    python -B -m ejecucion.consola --cerrar-y-bloquear
    python -B -m ejecucion.consola --volver-a-local
"""
import argparse
import os
import sys
import time

from . import VERSION
from . import config as configuracion
from .armado import LIVE_LECTURA, armar_live, requisitos_live
from .arranque import (ESTADO, RAIZ, abrir_cliente, abrir_evidencias, abrir_libro, candado_de, elegir_cuenta,
                       hay_ejecutor_activo, libros_existentes)
from .cliente import Autorizacion, ClienteLiveLectura, ClienteSandboxLectura, PresupuestoGET
from .diagnostico import diagnosticar, texto as texto_diagnostico
from .diario import DiarioSeguro, legible
from .ejecutor import DEL_OPERADOR, Ejecutor
from .errores import CandadoOcupado, ErrorEjecucion
from .formato import utc
from .modos import LIVE, LIVE_READ_ONLY, LOCAL, SANDBOX, entorno_de
from .secretos import enmascarar, pedir_clave, redactar
from .transporte import TransporteHTTPS

INCOMPATIBLES_CON_EVIDENCIA = {"SIN_SINCRONIZAR", "NIVEL_INCIERTO", "REGLAS_DISTINTAS", "ACTIVIDAD_EXTERNA",
                               "INFORMACION_CRITICA", "COPIA_ACTIVA", "CUENTA_INACTIVA", "VENCIMIENTO", "FLUJO"}


def cabecera(config, aviso, mostrar):
    mostrar("")
    mostrar(f"ASCENTLAB {VERSION}   |   CONSOLA DE OPERADOR   |   SOLO EN ESTA PC")
    mostrar(f"Modo configurado: {config.modo}   |   LIVE {'HABILITADO EN CONFIGURACIÓN, DESARMADO' if config.live.habilitado else 'DESACTIVADO'}")
    if config.cuenta_permitida:
        mostrar(f"Cuenta permitida: {enmascarar(config.cuenta_permitida)}")
    if aviso:
        mostrar(f"CONFIGURACIÓN INVÁLIDA: {aviso}")
        mostrar("El sistema queda en LOCAL y sin escrituras hasta corregir ejecucion.json.")
    for nota in config.avisos:
        mostrar(f"Aviso: {nota}")


# ── estado local, sin red ────────────────────────────────────────────────────────────────
def estado_local(config, estado=ESTADO, mostrar=print):
    """Lee el registro durable. No usa la red ni pide claves."""
    if not config.cuenta_permitida:
        mostrar("Sin cuenta configurada. El modo es LOCAL: no hay órdenes ni posiciones externas.")
        return 0
    entornos = libros_existentes(estado, config.cuenta_permitida)
    if not entornos:
        mostrar("Todavía no hay registro de ejecución para la cuenta configurada.")
        return 0
    for entorno in entornos:
        libro = abrir_libro(estado, entorno, config.cuenta_permitida)
        try:
            activo = hay_ejecutor_activo(estado, entorno, config.cuenta_permitida)
            mostrar(f"\nEntorno {entorno} · cuenta {enmascarar(config.cuenta_permitida)} · "
                    f"{'hay un ejecutor en marcha' if activo else 'sin ejecutor en marcha'}")
            bloqueos = libro.bloqueos()
            mostrar("Bloqueos: " + (", ".join(f"{c}{' (persistente)' if b['persistente'] else ''}"
                                               for c, b in bloqueos.items()) or "ninguno"))
            viva = libro.intencion_viva()
            if viva:
                mostrar(f"Intención viva: {viva['estado']} · {viva['mercado']} {viva['lado']} {viva['cantidad']} · "
                        f"llenado {viva['llenado']} · orden {viva['order_id'] or 'sin acuse'} · "
                        f"client_order_id {viva['client_order_id']}")
            else:
                mostrar("Intención viva: ninguna (según el último estado guardado)")
            for incidente in libro.incidentes():
                mostrar(f"INCIDENTE ABIERTO: {incidente['clase']} · {incidente['detalle']} · desde {utc(incidente['abierto'])}")
            r = libro.riesgo()
            mostrar(f"Riesgo: base del día {r['base_dia']} · racha {r['racha']} · "
                    f"pausa diaria {'sí' if r['pausa_dia'] else 'no'} · corte {'sí' if r['corte'] else 'no'} · "
                    f"nivel {r['nivel']} · meta {r['meta']}")
            pendientes = libro.operaciones(estados=("PREPARADA", "ENVIADA", "INCIERTA"))
            if pendientes:
                mostrar(f"Operaciones sin resolver: {len(pendientes)}. Se concilian al abrir una sesión.")
        finally:
            libro.cerrar()
    mostrar("\nEste estado es el último guardado. La plataforma es la única fuente de posiciones y saldo.")
    return 0


# ── pausar entradas ──────────────────────────────────────────────────────────────────────
def pausar(config, estado=ESTADO, mostrar=print):
    """Impide nuevas aperturas desde ya. Si hay un ejecutor en marcha, cancela sus entradas pendientes."""
    if not config.cuenta_permitida:
        mostrar("El modo es LOCAL y no hay cuenta configurada: no hay entradas externas que pausar.")
        return 0
    entornos = libros_existentes(estado, config.cuenta_permitida)
    if config.modo != LOCAL and entorno_de(config.modo).nombre not in entornos:
        entornos.append(entorno_de(config.modo).nombre)
    for entorno in entornos:
        libro = abrir_libro(estado, entorno, config.cuenta_permitida)
        try:
            libro.bloquear("PAUSA_OPERADOR", "Pausa pedida desde la consola de operador", True)
            if hay_ejecutor_activo(estado, entorno, config.cuenta_permitida):
                libro.pedir_mando("PAUSAR_ENTRADAS")
                mostrar(f"{entorno}: ENTRADAS PAUSADAS. El ejecutor en marcha cancela sus entradas pendientes y "
                        "mantiene la vigilancia y las protecciones.")
            else:
                mostrar(f"{entorno}: ENTRADAS PAUSADAS en el registro. No hay un ejecutor en marcha. "
                        "Si quedó una entrada pendiente, usá Cerrar y bloquear.")
        finally:
            libro.cerrar()
    return 0


# ── cerrar y bloquear ────────────────────────────────────────────────────────────────────
def cerrar_y_bloquear(config, estado=ESTADO, leer=input, pedir=pedir_clave, mostrar=print, transporte=None,
                      esperar=time.sleep, reloj=time.time, espera_maxima=120):
    if config.modo not in (SANDBOX, LIVE):
        mostrar("Cerrar y bloquear necesita un modo con permiso de operar (SANDBOX o LIVE)." if config.modo != LOCAL
                else "El modo es LOCAL: no hay posiciones externas que cerrar.")
        if config.modo == LIVE_READ_ONLY:
            mostrar("En LIVE_READ_ONLY este programa no puede escribir. Cerrá la posición en la plataforma.")
            pausar(config, estado, mostrar)
        return 1
    entorno, cuenta = entorno_de(config.modo), config.cuenta_permitida
    frase = f"CERRAR {entorno.nombre.upper()} {enmascarar(cuenta)}"
    mostrar(f"\nCERRAR Y BLOQUEAR · entorno {entorno.nombre.upper()} · cuenta {enmascarar(cuenta)}")
    mostrar("Bloquea entradas, cancela las entradas propias, cierra solo la exposición que abrió AscentLab y "
            "deja las protecciones puestas hasta confirmar posición cero.")
    if leer(f"Para confirmar escribí exactamente: {frase}\n> ").strip() != frase:
        mostrar("La confirmación no coincide. No se envió nada.")
        return 1
    libro = abrir_libro(estado, entorno.nombre, cuenta, reloj)
    try:
        libro.bloquear("CIERRE_Y_BLOQUEO", "Pedido desde la consola de operador", True)
        if hay_ejecutor_activo(estado, entorno.nombre, cuenta):
            mando = libro.pedir_mando("CERRAR_Y_BLOQUEAR", f"{entorno.nombre}|{cuenta}")
            mostrar("Hay un ejecutor en marcha: se le pidió el cierre. Esperando su resultado…")
            limite = reloj() + espera_maxima
            while reloj() < limite:
                fila = libro.mando(mando)
                if fila["resultado"]:
                    mostrar(f"Resultado: {fila['resultado']}")
                    return 0 if fila["resultado"] == "CIERRE_CONFIRMADO" else 2
                esperar(1)
            mostrar("CIERRE SIN CONFIRMAR: el ejecutor no respondió a tiempo. Revisá la cuenta en la plataforma.")
            return 2
        with candado_de(estado, entorno.nombre, cuenta):
            evidencias = abrir_evidencias(estado, reloj)
            try:
                clave = pedir("Clave con permiso de operar", entorno)
                autorizacion = Autorizacion(config.modo, cuenta, abrir=False, reducir=True)
                cliente = abrir_cliente(config.modo, clave, evidencias, autorizacion, transporte, reloj)
                elegir_cuenta(cliente, config, config.modo)
                ejecutor = Ejecutor(config.modo, cliente, libro, config, autorizacion,
                                    DiarioSeguro(lambda evento: None, mostrar), reloj, esperar=esperar)
                ejecutor.iniciar()
                resultado = ejecutor.cerrar_y_bloquear(entorno.nombre, cuenta, "consola de operador")
            finally:
                evidencias.cerrar()
        mostrar(f"Resultado: {resultado}")
        if resultado != "CIERRE_CONFIRMADO":
            mostrar("CIERRE SIN CONFIRMAR. Revisá posiciones y órdenes en la plataforma.")
        return 0 if resultado == "CIERRE_CONFIRMADO" else 2
    except CandadoOcupado as error:
        mostrar(str(error))
        return 2
    except ErrorEjecucion as error:
        mostrar(f"No se completó: {redactar(str(error))}")
        mostrar("CIERRE SIN CONFIRMAR. Las entradas quedan bloqueadas. Revisá la cuenta en la plataforma.")
        return 2
    finally:
        libro.cerrar()


# ── reanudar ─────────────────────────────────────────────────────────────────────────────
def reanudar(config, estado=ESTADO, leer=input, mostrar=print):
    """Levanta bloqueos del operador, uno por uno y por nombre. No arma Live."""
    if not config.cuenta_permitida:
        mostrar("Sin cuenta configurada: no hay bloqueos que levantar.")
        return 0
    for entorno in libros_existentes(estado, config.cuenta_permitida):
        libro = abrir_libro(estado, entorno, config.cuenta_permitida)
        try:
            vigentes = [c for c in libro.bloqueos() if c in DEL_OPERADOR]
            if not vigentes:
                mostrar(f"{entorno}: no hay bloqueos del operador.")
                continue
            mostrar(f"{entorno}: bloqueos que podés levantar: {', '.join(vigentes)}")
            elegidos = [c.strip().upper() for c in leer(
                "Escribí los nombres a levantar, separados por coma, o Enter para no tocar nada\n> ").split(",")]
            elegidos = [c for c in elegidos if c in vigentes]
            if not elegidos:
                mostrar("No se levantó nada.")
                continue
            if hay_ejecutor_activo(estado, entorno, config.cuenta_permitida):
                libro.pedir_mando("REANUDAR", ",".join(elegidos))
                mostrar("Se pidió al ejecutor en marcha. Live no se arma con esto.")
            else:
                viva = libro.intencion_viva()
                for causa in elegidos:
                    if causa in ("INCIDENTE_PROTECCION", "CIERRE_SIN_CONFIRMAR") and viva:
                        mostrar(f"{causa}: no se levanta mientras haya una intención viva sin conciliar.")
                        continue
                    libro.desbloquear(causa)
                    if causa == "CORTE_INTERNO":
                        libro.guardar_riesgo(corte=0)
                    mostrar(f"{causa}: levantado.")
        finally:
            libro.cerrar()
    return 0


# ── volver a LOCAL ───────────────────────────────────────────────────────────────────────
def volver_a_local(carpeta=RAIZ, mostrar=print):
    if configuracion.volver_a_local(carpeta):
        mostrar("Modo LOCAL restablecido y Live deshabilitado en ejecucion.json.")
    else:
        mostrar("No hay ejecucion.json: el modo ya es LOCAL.")
    mostrar("LOCAL no envía órdenes. Si quedó una posición abierta en la plataforma, sigue allí con sus "
            "protecciones: usá Cerrar y bloquear antes de volver a LOCAL, o cerrala en la plataforma.")
    return 0


# ── diagnóstico y observación con red ────────────────────────────────────────────────────
def diagnostico(config, modo=None, estado=ESTADO, pedir=pedir_clave, mostrar=print, transporte=None,
                reloj=time.time):
    """Diagnóstico previo sin escritura. En Live usa siempre el cliente de solo lectura."""
    modo = modo or config.modo
    if modo == LOCAL:
        mostrar("El modo es LOCAL: no hay nada que diagnosticar fuera de esta PC. Usá INICIAR.cmd --verificar.")
        return None
    modo_lectura = LIVE_READ_ONLY if modo == LIVE else modo
    entorno = entorno_de(modo_lectura)
    evidencias = abrir_evidencias(estado, reloj)
    try:
        clave = pedir("Clave de lectura" if modo_lectura == LIVE_READ_ONLY else "Clave de prueba", entorno)
        autorizacion = Autorizacion(modo_lectura, config.cuenta_permitida)
        cliente = abrir_cliente(modo_lectura, clave, evidencias, autorizacion, transporte, reloj)
        informe = diagnosticar(cliente, config, modo_lectura, reloj)
        mostrar(texto_diagnostico(informe))
        return informe
    except ErrorEjecucion as error:
        mostrar(f"Diagnóstico interrumpido: {redactar(str(error))}")
        return None
    finally:
        evidencias.cerrar()


def observar(config, minutos=10, estado=ESTADO, pedir=pedir_clave, mostrar=print, transporte=None,
             abrir_flujo=None, reloj=time.time, dormir=time.sleep, registro=None):
    """LIVE_READ_ONLY: concilia la cuenta del desafío y sigue su flujo sin poder escribir."""
    from .flujo import FlujoCuenta, ProcesadorFlujo, abrir_websocket
    from .vigilancia import Vigilancia
    if config.modo not in (LIVE_READ_ONLY, LIVE):
        mostrar("La observación de solo lectura usa el modo LIVE_READ_ONLY (o LIVE, sin armar).")
        return 1
    modo, entorno, cuenta = LIVE_READ_ONLY, entorno_de(LIVE_READ_ONLY), config.cuenta_permitida
    evidencias = abrir_evidencias(estado, reloj)
    candado = candado_de(estado, entorno.nombre, cuenta)
    libro = vigilancia = None
    try:
        candado.tomar()
        clave = pedir("Clave de lectura del desafío", entorno)
        autorizacion = Autorizacion(modo, cuenta)
        cliente = abrir_cliente(modo, clave, evidencias, autorizacion, transporte, reloj)
        elegir_cuenta(cliente, config, modo)
        libro = abrir_libro(estado, entorno.nombre, cuenta, reloj)
        diario = DiarioSeguro(registro or (lambda evento: None), mostrar)
        ejecutor = Ejecutor(modo, cliente, libro, config, autorizacion, diario, reloj)
        conciliado = ejecutor.iniciar()
        procesador = ProcesadorFlujo(ejecutor, libro, entorno, cuenta, reloj)
        flujo = FlujoCuenta(entorno, clave, procesador, abrir_flujo or abrir_websocket, reloj, dormir)
        vigilancia = Vigilancia(ejecutor, flujo, dormir=dormir).iniciar()
        fin = reloj() + minutos * 60
        mostrar(f"Observando {enmascarar(cuenta)} durante {minutos} minutos. Ctrl+C para terminar antes.")
        while reloj() < fin and vigilancia.viva:
            dormir(5)
        en_vivo = ejecutor.estado()
        vigilancia.detener()
        vigilancia = None
        final = ejecutor.informe_final()
        final["flujo"], final["causas"] = en_vivo["flujo"], en_vivo["causas"]
        impedimentos = INCOMPATIBLES_CON_EVIDENCIA & set(final["causas"])
        if conciliado and not impedimentos and final["nivel"] is not None:
            vale = evidencias.registrar(LIVE_LECTURA, entorno.nombre, cuenta, final["nivel"],
                                        f"Conciliación de solo lectura. Flujo {final['flujo']}.", cliente.transporte)
            mostrar("Conciliación de solo lectura registrada como evidencia." if vale else
                    "Conciliación correcta, sin valor de evidencia: no se usó la plataforma real.")
        else:
            mostrar("La conciliación no sirve como evidencia: " + (", ".join(sorted(impedimentos)) or "sin conciliar"))
        return 0
    except KeyboardInterrupt:
        mostrar("Observación detenida. No se envió ninguna orden.")
        return 0
    except (CandadoOcupado, ErrorEjecucion) as error:
        mostrar(f"No se pudo observar: {redactar(str(error))}")
        return 2
    finally:
        if vigilancia:
            vigilancia.detener()
        if libro:
            libro.cerrar()
        candado.soltar()
        evidencias.cerrar()


# ── sesión con Codex en un modo externo ──────────────────────────────────────────────────
def sesion(config, estado=ESTADO, leer=input, pedir=pedir_clave, mostrar=print):
    """Sesión de ejecución con Codex en SANDBOX o LIVE. Necesita el entorno .venv del piloto."""
    import agente
    import datos
    import piloto
    from instrumentos import ficha, seleccionar
    from . import sesion as sesiones
    from .contrato import AdaptadorPlataforma
    from .flujo import FlujoCuenta, ProcesadorFlujo
    from .vigilancia import Vigilancia
    try:
        from websockets.sync.client import connect
    except ImportError:
        mostrar("Falta websockets 16.0. Abrí INICIAR.cmd y elegí 1 para preparar el entorno .venv.")
        return 1
    modo = config.modo
    if modo not in (SANDBOX, LIVE):
        mostrar(f"El modo configurado es {modo}. La sesión de ejecución exige SANDBOX o LIVE en ejecucion.json.")
        return 1
    entorno, cuenta = entorno_de(modo), config.cuenta_permitida
    mostrar(f"\nSESIÓN DE EJECUCIÓN · {modo} · cuenta {enmascarar(cuenta)}")
    mostrar("Un ensayo en Sandbox demuestra integración técnica. No demuestra rendimiento ni aprobación del desafío."
            if modo == SANDBOX else "LIVE arranca DESARMADO. Sin la confirmación de esta sesión no se abre nada.")
    mercados = seleccionar(leer("Símbolos separados por coma o Enter para NAS100, BTCUSDT y ETHUSDT > "))
    for s in mercados:
        mostrar(f"  {s}  |  {ficha(s).clase}  |  {ficha(s).proveedor} / {ficha(s).simbolo}")
    agente.verificar_sesion()
    ciclos = {"2": 1, "3": 6, "4": 96}.get(leer("Consultas a Codex: 2 = una sola, sin operar · 3 = hasta 6 · 4 = hasta 96 > ").strip())
    if ciclos is None:
        mostrar("Cancelado antes de consultar mercados o modelos.")
        return 1
    nombre = agente.nombre_modelo(leer("ID del modelo o Enter para el predeterminado de Codex CLI > "))
    if leer(f"Hasta {ciclos} consultas, que consumen el cupo de tu plan. Para seguir escribí {ciclos} > ").strip() != str(ciclos):
        mostrar("Cancelado antes de consultar mercados o modelos.")
        return 1
    evidencias = abrir_evidencias(estado)
    candado = candado_de(estado, entorno.nombre, cuenta)
    libro = vigilancia = ejecutor = None
    try:
        candado.tomar()
        clave = pedir("Clave con permiso de operar", entorno)
        clave_datos = clave if modo == SANDBOX else pedir("Clave de prueba para precios", entorno_de(SANDBOX))
        datos.clave_prueba(clave_datos.revelar())
        autorizacion = Autorizacion(modo, cuenta, nivel=config.nivel_declarado, abrir=False, reducir=True)
        cliente = abrir_cliente(modo, clave, evidencias, autorizacion)
        elegir_cuenta(cliente, config, modo)
        mostrar(texto_diagnostico(diagnosticar(cliente, config, modo, time.time, con_calendario=False)))
        libro = abrir_libro(estado, entorno.nombre, cuenta)
        registro = piloto.Registro(RAIZ / "resultados")
        mostrar(f"Registro local en {registro.ruta}")
        diario = DiarioSeguro(registro, mostrar)
        ejecutor = Ejecutor(modo, cliente, libro, config, autorizacion, diario, sesion=registro.ruta.name)
        ejecutor.iniciar()
        procesador = ProcesadorFlujo(ejecutor, libro, entorno, cuenta)
        vigilancia = Vigilancia(ejecutor, FlujoCuenta(entorno, clave, procesador)).iniciar()
        for _ in range(20):                 # el flujo entrega el estado completo en pocos segundos
            if ejecutor.flujo_ok:
                break
            time.sleep(0.5)
        if modo == SANDBOX:
            frase = f"OPERAR SANDBOX {enmascarar(cuenta)}"
            if leer(f"Para habilitar entradas de prueba en esta sesión escribí exactamente: {frase}\n> ").strip() != frase:
                mostrar("Sin confirmación: la sesión queda en observación, sin entradas.")
            else:
                autorizacion.armar(cuenta, None)
        else:
            armado, motivos = armar_live(config, evidencias, autorizacion, cuenta, entorno.nombre, ejecutor.nivel,
                                         set(libro.bloqueos()), leer)
            if not armado:
                mostrar("LIVE SIGUE DESARMADO:")
                for motivo in motivos:
                    mostrar(f"  · {motivo}")
                mostrar("No se consulta a Codex en una sesión que no puede abrir. Usá la observación de solo lectura.")
                return 1
            mostrar("LIVE ARMADO para esta sesión. Se desarma al cerrar, al reiniciar o ante cualquier transición.")
        modelo = agente.Codex(nombre, ciclos)
        with connect(datos.URL, additional_headers={"Authorization": "Bearer " + clave_datos.revelar()},
                     compression="deflate", open_timeout=12, close_timeout=5, proxy=None) as ws:
            if ciclos > 1:
                mostrar("Dejá la PC despierta y la consola abierta. Ctrl+C detiene la sesión y conserva las protecciones.")
            sesiones.operar(ws, modelo, diario, ciclos, AdaptadorPlataforma(ejecutor), mercados=mercados)
        return 0
    except KeyboardInterrupt:
        mostrar("Sesión detenida por el operador.")
        return 0
    except (CandadoOcupado, ErrorEjecucion, agente.ErrorCodex, ValueError) as error:
        mostrar(f"Sesión interrumpida: {redactar(str(error))}")
        return 2
    finally:
        if vigilancia:
            vigilancia.detener()
        if ejecutor is not None:
            final = ejecutor.informe_final()
            if final["posicion"] or final["orden_pendiente"]:
                mostrar("\nATENCIÓN: queda exposición o una orden pendiente en la plataforma.")
                mostrar(f"  Posición: {legible(final['posicion'])}")
                mostrar(f"  Orden pendiente: {legible(final['orden_pendiente'])}")
                mostrar(f"  Cobertura: {legible(final['cobertura'])}")
                mostrar("  Las protecciones nativas no se tocaron. Para cerrar: EJECUCION.cmd, opción C.")
            else:
                mostrar("\nSin exposición ni órdenes propias pendientes según la última conciliación.")
        if libro:
            libro.cerrar()
        candado.soltar()
        evidencias.cerrar()


def cuentas(estado=ESTADO, leer=input, pedir=pedir_clave, mostrar=print, transporte=None, reloj=time.time):
    """Lista las cuentas que ve una clave, con su identificador, para completar `cuenta_permitida`.

    Solo lee (una consulta). Muestra el identificador completo en esta consola porque hace
    falta copiarlo a ejecucion.json; no lo escribe en el diario ni guarda la clave.
    """
    eleccion = leer("Entorno de la clave: S = Sandbox (fp_test_)  ·  L = Live, solo lectura (fp_live_) > ").strip().upper()
    clase = {"S": ClienteSandboxLectura, "L": ClienteLiveLectura}.get(eleccion)
    if clase is None:
        mostrar("Cancelado. No se envió nada.")
        return 1
    entorno = clase.ENTORNO
    evidencias = abrir_evidencias(estado, reloj)
    try:
        clave = pedir("Clave de prueba" if eleccion == "S" else "Clave de lectura del desafío", entorno)
        presupuesto = PresupuestoGET(entorno, reloj, evidencias.lecturas(entorno.nombre),
                                     lambda t: evidencias.anotar_lectura(entorno.nombre, t))
        cliente = clase(clave, transporte or TransporteHTTPS(), presupuesto, reloj)
        cliente.verificar_entorno()
        lista = cliente.cuentas()
    except ErrorEjecucion as error:
        mostrar(f"No se pudieron leer las cuentas: {redactar(str(error))}")
        return 2
    finally:
        evidencias.cerrar()
    mostrar(f"\nCuentas que ve esta clave en {entorno.nombre} ({len(lista)}):")
    for c in lista:
        mostrar(f"  id {c.get('id')}  ·  número {c.get('account_number')}  ·  «{str(c.get('display_name'))[:40]}»  ·  "
                f"{c.get('stage')} · {c.get('status')}  ·  saldo {c.get('balance')} de {c.get('starting_balance')} inicial")
    mostrar("Copiá el id de la cuenta elegida en \"cuenta_permitida\" de ejecucion.json.")
    if eleccion == "L" and len(lista) != 1:
        mostrar("En Live la clave debe ver UNA sola cuenta: creala con Selected Accounts y solo la cuenta Ascent.")
    return 0


def requisitos(config, estado=ESTADO, mostrar=print):
    """Qué falta para poder armar Live. No arma nada."""
    evidencias = abrir_evidencias(estado)
    try:
        faltan = requisitos_live(config, evidencias, config.cuenta_permitida, config.nivel_declarado)
    finally:
        evidencias.cerrar()
    mostrar("\nESTADOS DE HABILITACIÓN")
    mostrar("  Implementación                       hecha")
    mostrar("  Validación offline                   `python -B -m unittest` desde la carpeta del proyecto")
    mostrar("  Aceptación de Sandbox                PRUEBA-SANDBOX.cmd (la inicia el titular)")
    mostrar("  Verificación Live de solo lectura    opción 4 de esta consola, modo LIVE_READ_ONLY")
    mostrar("  Habilitación de Live                 DESACTIVADA" if faltan else
            "  Habilitación de Live                 requisitos cumplidos; falta la confirmación de cada sesión")
    for falta in faltan:
        mostrar(f"    · {falta}")
    return faltan


def menu(leer=input, mostrar=print):
    while True:
        config, aviso = configuracion.cargar_segura(RAIZ)
        cabecera(config, aviso, mostrar)
        mostrar("\n1  Estado guardado en esta PC. Sin red.")
        mostrar("2  Diagnóstico previo sin escritura. Pide una clave de lectura.")
        mostrar("3  Sesión de ejecución con Codex (SANDBOX o LIVE, según ejecucion.json).")
        mostrar("4  Observar la cuenta del desafío en solo lectura (LIVE_READ_ONLY).")
        mostrar("5  Qué falta para habilitar Live.")
        mostrar("6  Listar las cuentas que ve una clave, para completar cuenta_permitida. Solo lectura.")
        mostrar("P  PAUSAR ENTRADAS")
        mostrar("C  CERRAR Y BLOQUEAR")
        mostrar("R  Reanudar: levantar bloqueos del operador")
        mostrar("L  Volver a LOCAL")
        mostrar("0  Salir")
        eleccion = leer("\nElegí una opción > ").strip().upper()
        if eleccion == "0":
            return 0
        if eleccion == "1":
            estado_local(config, mostrar=mostrar)
        elif eleccion == "2":
            diagnostico(config, mostrar=mostrar)
        elif eleccion == "3":
            sesion(config, leer=leer, mostrar=mostrar)
        elif eleccion == "4":
            registro = None
            if config.modo in (LIVE_READ_ONLY, LIVE):
                import piloto
                registro = piloto.Registro(RAIZ / "resultados")     # para verlo en el panel
                mostrar(f"Registro local en {registro.ruta}")
            observar(config, mostrar=mostrar, registro=registro)
        elif eleccion == "5":
            requisitos(config, mostrar=mostrar)
        elif eleccion == "6":
            cuentas(leer=leer, mostrar=mostrar)
        elif eleccion == "P":
            pausar(config, mostrar=mostrar)
        elif eleccion == "C":
            cerrar_y_bloquear(config, leer=leer, mostrar=mostrar)
        elif eleccion == "R":
            reanudar(config, leer=leer, mostrar=mostrar)
        elif eleccion == "L":
            volver_a_local(mostrar=mostrar)


def main(argv=None):
    os.chdir(RAIZ)
    p = argparse.ArgumentParser(description="Consola de operador local de AscentLab.")
    grupo = p.add_mutually_exclusive_group()
    grupo.add_argument("--estado", action="store_true", help="Mostrar el estado guardado, sin red.")
    grupo.add_argument("--pausar", action="store_true", help="Pausar entradas.")
    grupo.add_argument("--cerrar-y-bloquear", action="store_true", help="Cerrar la exposición gestionada y bloquear.")
    grupo.add_argument("--volver-a-local", action="store_true", help="Dejar el modo en LOCAL.")
    grupo.add_argument("--requisitos", action="store_true", help="Qué falta para habilitar Live.")
    a = p.parse_args(argv)
    if a.volver_a_local:
        return volver_a_local()
    config, aviso = configuracion.cargar_segura(RAIZ)
    if a.estado or a.pausar or a.cerrar_y_bloquear or a.requisitos:
        cabecera(config, aviso, print)
    if a.estado:
        return estado_local(config)
    if a.pausar:
        return pausar(config)
    if a.cerrar_y_bloquear:
        return cerrar_y_bloquear(config)
    if a.requisitos:
        requisitos(config)
        return 0
    return menu()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nConsola cerrada. No se envió nada desde esta ventana.")
