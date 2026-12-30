"""Ensayos observacionales. Solo se consultan precios. La cartera es local."""
from collections import deque
from datetime import datetime, timezone
import json
from pathlib import Path
import time

import agente
from datos import obtener
from motor import Motor, VENTANA, fecha

from instrumentos import PRESELECCION as MERCADOS
INTERVALO = 15
RETRASO = 12


class Registro:
    def __init__(self, directorio):
        nombre = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S-%fZ")
        ruta = Path(directorio) / nombre
        ruta.mkdir(parents=True, exist_ok=False)
        self.ruta = ruta

    def __call__(self, evento):
        with (self.ruta / "diario.jsonl").open("a", encoding="utf-8") as archivo:
            archivo.write(json.dumps(evento, ensure_ascii=False) + "\n")
        if evento["tipo"] in ("DECISION", "ENTRADA", "SALIDA", "VETO", "DESCARTADA",
                              "NIVEL_SUPERADO", "RESUMEN", "COMIENZO", "INTERRUMPIDO"):
            print(json.dumps(evento, ensure_ascii=False, indent=2), flush=True)


def ultimo_cierre(ahora):
    return int((ahora - RETRASO) // 60) * 60


def comprobar_reloj(ws, reloj=time.time):
    """Rechazar una PC desincronizada antes de enviar datos al modelo."""
    antes = reloj()
    ws.send(json.dumps({"op":"req", "id":4711, "method":"ping"}))
    r = json.loads(ws.recv(timeout=10))
    despues = reloj()
    valor = r.get("result")
    if isinstance(valor, dict):
        valor = valor.get("time", valor.get("serverTime"))
    if (r.get("op") != "res" or r.get("id") != 4711 or type(valor) not in (float,int)
            or not antes - 3 <= valor / 1000 <= despues + 3 or despues - antes > 8):
        raise ValueError("Revisá la sincronización del reloj de la PC y la conexión.")


def instantanea(motor, historial, t):
    return {"cuenta":motor.contexto(t,historial), "intervalo_minutos":1,
            "formato":"apertura, máximo, mínimo, cierre",
            "mercados":{s:list(historial[s]) for s in historial}}


def preparar(ws, reloj=time.time, dormir=time.sleep, mercados=MERCADOS):
    comprobar_reloj(ws, reloj)
    ahora = reloj()
    if ahora % 60 < RETRASO:
        dormir(RETRASO - ahora % 60 + 0.05)
    fin = ultimo_cierre(reloj())
    lote = obtener(ws, mercados, fin - VENTANA*60, fin)
    if reloj() - fin >= 60:
        # Una vez al inicio se puede cruzar el cambio de minuto.
        nuevo = ultimo_cierre(reloj())
        if nuevo > fin:
            lote.update(obtener(ws, mercados, fin, nuevo))
            fin = nuevo
    historial = {s:deque((v[s].datos() for v in lote.values()), maxlen=VENTANA)
                 for s in mercados}
    return fin, historial


def resumen(m, modelo, registro, final):
    r = m.resumen()
    if m.estado == "EN_CURSO":
        r["estado"] = final
    r.update(tipo="RESUMEN", consultas=modelo.usadas)
    registro(r)
    return r


def observar(ws, modelo, registro, ciclos=6, reloj=time.time, dormir=time.sleep, mercados=MERCADOS):
    """Cada decisión se formula antes de la apertura que podrá ejecutarla."""
    if ciclos not in (1, 6, 96) or modelo.maximo != ciclos:
        raise ValueError("Configuración de consultas inválida")
    t, historial = preparar(ws, reloj, dormir, mercados)
    inicio = t
    m = Motor(t, hasta=4)
    registro(dict(tipo="COMIENZO", utc=fecha(t), modelo=modelo.modelo, mercados=mercados,
                  consultas_maximas=ciclos, objetivo_nivel=4, solo_simulacion=True))
    registro(dict(tipo="CONTEXTO_INICIAL", mercados={s:list(h) for s,h in historial.items()}))
    cursor = 0
    en_cola = None
    for i in range(1 if ciclos == 1 else ciclos * INTERVALO + 1):
        if m.estado != "EN_CURSO":
            break
        if i % INTERVALO == 0 and i < ciclos*INTERVALO and not m.pausa:
            if not 0 <= reloj()-t < 60:
                raise ValueError("Ventana vencida. Sincronizá el reloj o reiniciá la prueba.")
            ctx = instantanea(m, historial, t)
            d = agente.validar(modelo(ctx), ctx)
            recibido = reloj()
            aplicacion = t+60
            registro(dict(tipo="DECISION", utc=fecha(t), recibida=fecha(int(recibido)),
                          nivel=m.nivel, equity=str(m.equity), contexto_sha256=agente.huella(ctx),
                          decision=d, solo_lectura=ciclos==1))
            if ciclos == 1:
                return resumen(m,modelo,registro,"IA_VERIFICADA")
            if recibido >= aplicacion-1 or recibido < t:
                registro(dict(tipo="DESCARTADA", utc=fecha(t), motivo="Respuesta fuera de plazo"))
            else:
                en_cola = (aplicacion, d)
        # Se espera una vela cerrada que no estaba disponible al decidir.
        dormir(max(0,t+60+RETRASO-reloj()))
        if reloj() < t+60 or reloj() >= t+120:
            raise ValueError("Reloj o datos fuera de plazo. Se detuvo la simulación.")
        barras = obtener(ws, mercados, t, t+60)[t]
        if reloj() >= t+120:
            raise ValueError("La descarga llegó tarde. Se detuvo la simulación.")
        decision = None
        if en_cola and en_cola[0] == t:
            decision = en_cola[1]
            en_cola = None
        registro(dict(tipo="MARCAS", utc=fecha(t), precios={s:v.datos() for s,v in barras.items()}))
        m.paso(t, barras, decision)
        for evento in m.eventos[cursor:]:
            registro(evento)
        cursor = len(m.eventos)
        for s,v in barras.items():
            historial[s].append(v.datos())
        t += 60
        if (t-inicio)%300 == 0:
            print(f"{fecha(t)} | Simulación local | Nivel {m.nivel} | Equity USD {m.equity:.2f}",
                  flush=True)
    return resumen(m,modelo,registro,"FIN_DE_PRUEBA")
