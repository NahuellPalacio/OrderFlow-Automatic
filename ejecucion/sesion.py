"""Sesión con Codex sobre el contrato común de ejecución.

Conserva la semántica del piloto de v0.3: 30 velas cerradas de marca, una
consulta cada 15 minutos, decisión de solo lectura con una consulta, ESPERAR,
propuesta tardía descartada y veto. Cambia una sola cosa según el adaptador:

  · LOCAL: la decisión se aplica cuando llega la vela del minuto siguiente,
    con el motor y los fills simulados de siempre.
  · Modos externos: en la apertura del minuto siguiente se revalida la
    vigencia y, si corresponde, se envía una orden de mercado con una
    cotización ejecutable de ese momento. El resultado lo informa la plataforma.

Codex nunca recibe claves ni acceso a órdenes. Si no responde o agota su cupo
en un modo externo, se suspenden las entradas y la sesión sigue vigilando, sin
reintentar la inferencia ni cambiar de proveedor.
"""
import time

import agente
import piloto
from motor import fecha

INTERVALO, RETRASO = piloto.INTERVALO, piloto.RETRASO


def operar(ws, modelo, registro, ciclos, adaptador, reloj=time.time, dormir=time.sleep, mercados=piloto.MERCADOS):
    if ciclos not in (1, 6, 96) or modelo.maximo != ciclos:
        raise ValueError("Configuración de consultas inválida")
    t, historial = piloto.preparar(ws, reloj, dormir, mercados)
    inicio = t
    adaptador.comenzar(t)
    comienzo = dict(tipo="COMIENZO", utc=fecha(t), modelo=modelo.modelo, mercados=mercados,
                    consultas_maximas=ciclos, objetivo_nivel=4, solo_simulacion=adaptador.simulado)
    if not adaptador.simulado:
        comienzo["modo"] = adaptador.modo
    registro(comienzo)
    registro(dict(tipo="CONTEXTO_INICIAL", mercados={s: list(h) for s, h in historial.items()}))
    en_cola = None
    modelo_activo = True

    def cerrar(final):
        r = adaptador.resumen(final)
        r.update(tipo="RESUMEN", consultas=modelo.usadas)
        registro(r)
        return r

    for i in range(1 if ciclos == 1 else ciclos * INTERVALO + 1):
        if adaptador.terminado:
            break
        if i % INTERVALO == 0 and i < ciclos * INTERVALO and modelo_activo and adaptador.admite_consulta():
            if not 0 <= reloj() - t < 60:
                raise ValueError("Ventana vencida. Sincronizá el reloj o reiniciá la prueba.")
            ctx = {"cuenta": adaptador.contexto(t, historial), "intervalo_minutos": 1,
                   "formato": "apertura, máximo, mínimo, cierre",
                   "mercados": {s: list(historial[s]) for s in historial}}
            try:
                d = agente.validar(modelo(ctx), ctx)
            except agente.ErrorCodex as error:
                if adaptador.simulado:
                    raise
                # Sin modelo no hay entradas nuevas. La vigilancia de la cuenta no depende de Codex.
                d, modelo_activo = None, False
                adaptador.sin_modelo(str(error))
                registro(dict(tipo="ERROR_CODEX", utc=fecha(t), motivo=str(error)))
            if d is not None:
                recibido = reloj()
                aplicacion = t + 60
                huella = agente.huella(ctx)
                propuesta_id = None if ciclos == 1 else adaptador.registrar(d, t, huella, mercados)
                nivel, equity = adaptador.nivel_y_equity()
                decision = dict(tipo="DECISION", utc=fecha(t), recibida=fecha(int(recibido)), nivel=nivel,
                                equity=equity, contexto_sha256=huella, decision=d, solo_lectura=ciclos == 1)
                if propuesta_id:
                    decision["propuesta_id"] = propuesta_id
                registro(decision)
                if ciclos == 1:
                    return cerrar("IA_VERIFICADA")
                if recibido >= aplicacion - 1 or recibido < t:
                    registro(dict(tipo="DESCARTADA", utc=fecha(t), motivo="Respuesta fuera de plazo"))
                    adaptador.descartar(propuesta_id, "Respuesta fuera de plazo")
                elif adaptador.simulado:
                    en_cola = (aplicacion, d)
                else:
                    # Se espera la apertura prevista y se envía con datos de ese momento.
                    dormir(max(0, aplicacion - reloj()))
                    adaptador.al_abrir(aplicacion, d, propuesta_id)
        # Se espera una vela cerrada que no estaba disponible al decidir.
        dormir(max(0, t + 60 + RETRASO - reloj()))
        if reloj() < t + 60 or reloj() >= t + 120:
            raise ValueError("Reloj o datos fuera de plazo. Se detuvo la sesión.")
        barras = piloto.obtener(ws, mercados, t, t + 60)[t]
        if reloj() >= t + 120:
            raise ValueError("La descarga llegó tarde. Se detuvo la sesión.")
        decision = None
        if en_cola and en_cola[0] == t:
            decision = en_cola[1]
            en_cola = None
        registro(dict(tipo="MARCAS", utc=fecha(t), precios={s: v.datos() for s, v in barras.items()}))
        for evento in adaptador.al_cerrar_vela(t, barras, decision):
            registro(evento)
        for s, v in barras.items():
            historial[s].append(v.datos())
        t += 60
        if (t - inicio) % 300 == 0:
            print(f"{fecha(t)} | {adaptador.rotulo()}", flush=True)
    return cerrar("FIN_DE_PRUEBA")
