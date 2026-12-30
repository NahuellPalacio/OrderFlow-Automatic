"""Prueba de integración de Sandbox. Deshabilitada por defecto. La inicia el titular.

    PRUEBA-SANDBOX.cmd

Abre UNA posición de prueba protegida, dentro de los límites internos, en la
única cuenta de sandbox elegida en `ejecucion.json`, y la cierra. Valida, en orden:
conexión, apertura protegida, confirmación de fills y de salidas nativas,
desconexión controlada, conciliación, cierre y saldo final sin exposición ni
órdenes residuales. Si un paso falla, informa exactamente qué quedó pendiente.

Solo corre si `sandbox.prueba_habilitada` es true, con una clave fp_test_
ingresada con entrada oculta y después de mostrar la cuenta y la operación y
de recibir la confirmación escrita. Demuestra integración técnica. No demuestra
rendimiento, ni rentabilidad, ni aprobación del desafío.
"""
import os
import sys
import time

import agente

from . import config as configuracion
from .armado import SANDBOX_COMPLETA
from .arranque import (ESTADO, RAIZ, abrir_cliente, abrir_evidencias, abrir_libro, candado_de, elegir_cuenta)
from .cliente import Autorizacion
from .diario import DiarioSeguro, legible
from .ejecutor import Ejecutor
from .errores import CandadoOcupado, ErrorEjecucion
from .flujo import FlujoCuenta, ProcesadorFlujo, abrir_websocket
from .modos import ENTORNO_SANDBOX, SANDBOX
from .riesgo import Veto, cotizacion_de, dimensionar, reglas_de
from .secretos import enmascarar, pedir_clave, redactar
from .vigilancia import Vigilancia

PASOS = ("Conexión y cuenta", "Diagnóstico sin bloqueos", "Flujo de cuenta", "Apertura protegida",
         "Fills confirmados", "Salidas nativas confirmadas", "Desconexión controlada y reanudación",
         "Conciliación", "Cierre", "Sin exposición ni órdenes residuales")


class Informe:
    def __init__(self, mostrar):
        self.mostrar = mostrar
        self.pasos = {p: ("NO EJECUTADO", "") for p in PASOS}

    def ok(self, paso, detalle=""):
        self.pasos[paso] = ("OK", detalle)
        self.mostrar(f"  [OK]     {paso}{' · ' + detalle if detalle else ''}")

    def fallo(self, paso, detalle):
        self.pasos[paso] = ("FALLÓ", detalle)
        self.mostrar(f"  [FALLÓ]  {paso} · {detalle}")

    @property
    def completo(self):
        return all(estado == "OK" for estado, _ in self.pasos.values())

    def resumen(self):
        self.mostrar("\nRESULTADO DE LA PRUEBA DE SANDBOX")
        for paso in PASOS:
            estado, detalle = self.pasos[paso]
            self.mostrar(f"  {estado:<13} {paso}{' · ' + detalle if detalle else ''}")


def _esperar(condicion, plazo, reloj, dormir, paso=0.5):
    limite = reloj() + plazo
    while reloj() < limite:
        if condicion():
            return True
        dormir(paso)
    return condicion()


def ejecutar(config, estado=ESTADO, leer=input, pedir=pedir_clave, mostrar=print, transporte=None,
             abrir_flujo=None, reloj=time.time, dormir=time.sleep, registro=None, plazo=45):
    if config.modo != SANDBOX or not config.sandbox.habilitada:
        mostrar("La prueba de Sandbox está DESHABILITADA.")
        mostrar("Para habilitarla, en ejecucion.json poné \"modo\": \"SANDBOX\", la cuenta de sandbox en "
                "\"cuenta_permitida\" y \"sandbox\": {\"prueba_habilitada\": true}. Ver EJECUCION.md.")
        return 1
    entorno, cuenta = ENTORNO_SANDBOX, config.cuenta_permitida
    prueba = config.sandbox
    informe = Informe(mostrar)
    evidencias = abrir_evidencias(estado, reloj)
    candado = candado_de(estado, entorno.nombre, cuenta)
    libro = vigilancia = ejecutor = None
    mostrar("\nPRUEBA DE INTEGRACIÓN DE SANDBOX · una posición de prueba, protegida y cerrada")
    try:
        candado.tomar()
        clave = pedir("Clave de prueba con permiso de operar", entorno)
        autorizacion = Autorizacion(SANDBOX, cuenta, abrir=False, reducir=True)
        cliente = abrir_cliente(SANDBOX, clave, evidencias, autorizacion, transporte, reloj)
        ficha = elegir_cuenta(cliente, config, SANDBOX)
        informe.ok("Conexión y cuenta", f"cuenta {enmascarar(cuenta)} «{str(ficha.get('display_name'))[:40]}»")

        libro = abrir_libro(estado, entorno.nombre, cuenta, reloj)
        diario = DiarioSeguro(registro or (lambda evento: None), mostrar)
        ejecutor = Ejecutor(SANDBOX, cliente, libro, config, autorizacion, diario, reloj, esperar=dormir)
        conciliado = ejecutor.iniciar()
        actual = ejecutor.estado()
        prueba_cuenta = actual["cuenta_prueba"] or {}
        mostrar(f"\nCuenta de prueba   saldo {prueba_cuenta.get('saldo')} · equity {prueba_cuenta.get('equity')} · "
                f"inicial {prueba_cuenta.get('saldo_inicial')}")
        mostrar(f"Referencia Ascent  equity USD {actual['equity']} · piso USD 4750 · meta USD {actual['meta']} · "
                "el tamaño no escala con el saldo de la cuenta de prueba")
        if not conciliado or libro.bloqueos() or libro.intencion_viva():
            informe.fallo("Diagnóstico sin bloqueos", "bloqueos o intención previa: "
                          + (", ".join(sorted(libro.bloqueos())) or "hay una intención viva sin conciliar"))
            return 2
        informe.ok("Diagnóstico sin bloqueos")

        # Vista previa de la única operación que se va a enviar.
        try:
            reglas = reglas_de(prueba.mercado, cliente.mercados())
            lado = "buy" if prueba.lado == "LONG" else "sell"
            cot = cotizacion_de(cliente.cotizacion(reglas.market_id, lado, max(reglas.minimo, reglas.paso)))
            plan = dimensionar(prueba.mercado, prueba.lado, prueba.stop_pb, prueba.objetivo_pb, cot, reglas,
                               config.limites, config.ejecucion, ejecutor.eq_ref(),
                               ejecutor.control.estado()["base_dia"], ejecutor.politica)
        except Veto as veto:
            informe.fallo("Apertura protegida", f"vetada antes de enviar: {veto.motivo}")
            return 2
        mostrar("\nOPERACIÓN PROPUESTA (vista previa; el tamaño final se recalcula al enviar)")
        mostrar(f"  Cuenta      {enmascarar(cuenta)} (única cuenta elegida)")
        mostrar(f"  Mercado     {prueba.mercado} ({reglas.market_id}) · {prueba.lado} · orden de mercado")
        mostrar(f"  Cantidad    {plan.cantidad}  ·  nocional aproximado USD {plan.nocional:.2f}")
        mostrar(f"  Referencia  {plan.esperado}  ·  stop {plan.stop}  ·  objetivo {plan.objetivo}")
        mostrar(f"  Riesgo      USD {plan.riesgo:.2f} estimado, sobre la referencia Ascent de USD 5.000")
        mostrar(f"  Disparo     {plan.fuente_disparo}. Un stop no garantiza el precio de salida.")
        frase = f"EJECUTAR PRUEBA SANDBOX {enmascarar(cuenta)}"
        if leer(f"Para enviar esta operación de prueba escribí exactamente: {frase}\n> ").strip() != frase:
            mostrar("Sin confirmación. No se envió ninguna orden.")
            return 1

        procesador = ProcesadorFlujo(ejecutor, libro, entorno, cuenta, reloj)
        flujo = FlujoCuenta(entorno, clave, procesador, abrir_flujo or abrir_websocket, reloj, dormir)
        vigilancia = Vigilancia(ejecutor, flujo, dormir=dormir).iniciar()
        if not _esperar(lambda: ejecutor.flujo_ok is True, plazo, reloj, dormir):
            informe.fallo("Flujo de cuenta", ejecutor.flujo_causa or flujo.fatal or "sin estado completo a tiempo")
            return 2
        informe.ok("Flujo de cuenta", "estado completo recibido")

        autorizacion.armar(cuenta, None)
        decision = agente.propuesta(prueba.lado, prueba.mercado, prueba.stop_pb, prueba.objetivo_pb,
                                    "Prueba de integración de Sandbox iniciada por el titular")
        propuesta = ejecutor.proponer(decision, int(reloj()) - 60, "prueba-sandbox", [prueba.mercado])
        resultado = ejecutor.ejecutar(propuesta["id"])
        autorizacion.desarmar("la prueba envía una sola entrada")
        if resultado["estado"] in ("VETADA", "VENCIDA", "RECHAZADA", "SIN_EFECTO"):
            informe.fallo("Apertura protegida", f"{resultado['estado']}: {resultado['motivo']}")
            return 2
        informe.ok("Apertura protegida", f"client_order_id {resultado['client_order_id']}")

        def viva():
            return libro.intencion_viva() or {}

        if not _esperar(lambda: viva().get("estado") in ("LLENA", "PROTEGIDA"), plazo, reloj, dormir):
            informe.fallo("Fills confirmados", f"estado {viva().get('estado', 'sin intención viva')}")
            return 2
        informe.ok("Fills confirmados", f"{viva()['llenado']} a {viva()['precio_medio']}")
        if not _esperar(lambda: viva().get("estado") == "PROTEGIDA", plazo, reloj, dormir):
            informe.fallo("Salidas nativas confirmadas", f"estado {viva().get('estado')}. "
                          "La política de emergencia actúa por su cuenta.")
            return 2
        informe.ok("Salidas nativas confirmadas", f"stop {viva()['sl_order_id']} · objetivo {viva()['tp_order_id']}")

        conexiones = flujo.conexiones
        flujo.cortar()
        if not _esperar(lambda: flujo.conexiones > conexiones and ejecutor.flujo_ok is True, plazo, reloj, dormir):
            informe.fallo("Desconexión controlada y reanudación", ejecutor.flujo_causa or "no se recuperó el flujo")
            return 2
        informe.ok("Desconexión controlada y reanudación")
        if not ejecutor.conciliar("prueba de sandbox", critico=True) or viva().get("estado") != "PROTEGIDA":
            informe.fallo("Conciliación", f"estado {viva().get('estado')} tras conciliar")
            return 2
        informe.ok("Conciliación", "posición y protecciones coinciden con la plataforma")

        cierre = ejecutor.cerrar_y_bloquear(entorno.nombre, cuenta, "prueba de sandbox")
        if cierre != "CIERRE_CONFIRMADO":
            informe.fallo("Cierre", "cierre sin confirmar")
            return 2
        informe.ok("Cierre", "posición cero confirmada por la plataforma")
        ejecutor.conciliar("prueba de sandbox: verificación final", critico=True)
        if ejecutor.posiciones or ejecutor.ordenes or libro.intencion_viva():
            informe.fallo("Sin exposición ni órdenes residuales",
                          f"{len(ejecutor.posiciones)} posición(es) y {len(ejecutor.ordenes)} orden(es) abiertas")
            return 2
        ultima = libro.ultima_intencion()
        informe.ok("Sin exposición ni órdenes residuales",
                   f"saldo final {ejecutor._saldo()} · PnL neto de la prueba {ultima['pnl_neto']}")
        ejecutor.levantar(["CIERRE_Y_BLOQUEO"], "prueba de sandbox completa")
        vale = evidencias.registrar(SANDBOX_COMPLETA, entorno.nombre, cuenta, None,
                                    f"Prueba completa. PnL neto {ultima['pnl_neto']}.", cliente.transporte)
        mostrar("\nPrueba completa. " + ("Queda registrada como evidencia de Sandbox." if vale else
                                         "Sin valor de evidencia: no corrió contra la plataforma real."))
        mostrar("Una prueba técnica satisfactoria no demuestra rentabilidad.")
        return 0
    except KeyboardInterrupt:
        mostrar("Prueba interrumpida por el operador.")
        return 2
    except CandadoOcupado as error:
        mostrar(str(error))
        return 2
    except ErrorEjecucion as error:
        mostrar(f"Prueba interrumpida: {redactar(str(error))}")
        return 2
    finally:
        if vigilancia:
            vigilancia.detener()
        informe.resumen()
        if ejecutor is not None:
            try:
                final = ejecutor.informe_final()
                if final["posicion"] or final["orden_pendiente"] or final["incidentes"]:
                    mostrar("\nQUEDÓ PENDIENTE EN LA CUENTA DE SANDBOX:")
                    mostrar(f"  Posición         {legible(final['posicion'])}")
                    mostrar(f"  Orden pendiente  {legible(final['orden_pendiente'])}")
                    mostrar(f"  Cobertura        {legible(final['cobertura'])}")
                    mostrar(f"  Incidentes       {', '.join(final['incidentes']) or 'ninguno'}")
                    mostrar("  Las protecciones nativas siguen puestas. Para cerrar: EJECUCION.cmd, opción C, "
                            "o cerrá la posición en la plataforma.")
                elif not informe.completo:
                    mostrar("\nNo quedó exposición ni orden propia pendiente según la última conciliación.")
            except Exception:
                mostrar("\nNo se pudo leer el estado final. Revisá la cuenta de sandbox en la plataforma.")
        if libro:
            libro.cerrar()
        candado.soltar()
        evidencias.cerrar()


def main():
    os.chdir(RAIZ)
    config, aviso = configuracion.cargar_segura(RAIZ)
    if aviso:
        print(f"Configuración inválida: {aviso}")
        return 1
    registro = None
    if config.modo == SANDBOX and config.sandbox.habilitada:
        import piloto
        registro = piloto.Registro(RAIZ / "resultados")
        print(f"Registro local en {registro.ruta}")
    return ejecutar(config, registro=registro)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nPrueba detenida.")
