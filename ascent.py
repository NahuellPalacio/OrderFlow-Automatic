"""AscentLab 0.3. Solo simulación de archivos de velas cerradas."""
import argparse
from collections import deque
import csv
from decimal import Decimal as D, DecimalException
import json
from pathlib import Path
import sys
import agente
from motor import CAMPOS, Motor, VENTANA, Vela, cargar, fecha, leer_fecha


def simular(datos,decisor,cada=15,hasta=4,offset=0,friccion_pb=None):
    if cada < 1:
        raise ValueError("El intervalo debe ser positivo")
    inicio = next(iter(datos))+VENTANA*60
    m = Motor(inicio,hasta,offset,friccion_pb)
    historia = {s:deque(maxlen=VENTANA) for s in sorted(next(iter(datos.values())))}
    for t,velas in datos.items():
        if t >= inicio:
            d = None
            if (t-inicio)%(cada*60)==0 and not m.pausa and t < m.vence:
                # El precio de apertura t solo se utiliza después de decidir.
                c = dict(cuenta=m.contexto(t,historia),intervalo_minutos=1,formato="apertura, máximo, mínimo, cierre",
                         mercados={s:list(historia[s]) for s in historia})
                try:
                    d = agente.validar(decisor(c),c)
                except StopIteration:
                    m._fin(t,"DECISIONES_AGOTADAS")
                    break
                except agente.ErrorCodex as exc:
                    m.anotar(t,"ERROR_CODEX",motivo=str(exc))
                    print(str(exc),file=sys.stderr)
                    m._fin(t,"INTERRUMPIDO")
                    break
                except (OSError,ValueError,KeyError,TypeError) as exc:
                    m.anotar(t,"ERROR_MODELO",clase=type(exc).__name__)
                    m._fin(t,"INTERRUMPIDO")
                    break
                m.anotar(t,"DECISION",contexto_sha256=agente.huella(c),decision=d)
            m.paso(t,velas,d)
            if m.estado!="EN_CURSO":
                break
        for s,v in velas.items():
            historia[s].append(v.datos())
    return m


def ejemplo():
    """Trayectorias inventadas para verificar el circuito, sin predicción."""
    t = leer_fecha("2026-01-01T00:00:00Z")
    datos = {}
    anterior = [D(100),D(200)]
    for i in range(130):
        velas = {}
        for j,s in enumerate(["AAAUSDT","BBBUSDT"]):
            o = anterior[j]
            delta = ((i*17+7*j)%13-6)
            if 30<=i<46:
                delta = 7
            if 46<=i<66:
                delta = -8
            if 66<=i<96:
                delta = 9
            c = o + D(delta)/100*(j+1)
            velas[s] = Vela(o,max(o,c)+D(".04"),min(o,c)-D(".04"),c)
            anterior[j] = c
        datos[t+i*60] = velas
    return datos


class Guion:
    """Secuencia fija para demostración. No selecciona operaciones reales."""
    def __init__(self):
        self.n = 0

    def __call__(self,c):
        self.n += 1
        if c["cuenta"]["posicion"]:
            return agente.propuesta("CERRAR",motivo="Cierre de prueba con posición")
        if self.n in (1,2,3,6):
            return agente.propuesta("LONG" if self.n in (1,3) else "SHORT",
                                    "AAAUSDT" if self.n%2 else "BBBUSDT",
                                    55,100,"Entrada de prueba programada")
        return agente.propuesta(motivo="Abstención programada")


def escribir_csv(datos,ruta):
    with open(ruta,"x",encoding="utf-8",newline="") as f:
        w = csv.writer(f)
        w.writerow(CAMPOS)
        for t,velas in datos.items():
            for s,v in sorted(velas.items()):
                w.writerow([fecha(t),s,*v.datos()])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="tarea",required=True)
    demo = sub.add_parser("demo",help="Control sin red con datos y decisiones sintéticos")
    demo.add_argument("--exportar",type=Path,help="Guardar el CSV sintético")
    r = sub.add_parser("replay",help="Reproducir decisiones o pedirlas al modelo en un archivo local")
    r.add_argument("csv",type=Path)
    g = r.add_mutually_exclusive_group(required=True)
    g.add_argument("--grabacion",type=Path)
    g.add_argument("--modelo",help="Modelo disponible en Codex CLI o auto para el predeterminado de la CLI.")
    r.add_argument("--max-llamadas",type=int,help="Tope de consultas al proveedor por ejecución")
    r.add_argument("--continuar",type=Path,help="Reutiliza el prefijo de un diario anterior y pide solo las decisiones nuevas")
    r.add_argument("--cada",type=int,default=15,help="Minutos entre decisiones")
    r.add_argument("--hasta",type=int,choices=(2,3,4,5),default=4)
    r.add_argument("--offset",type=int,choices=range(0,60,10),default=0)
    r.add_argument("--friccion-pb",type=int,default=None,help="Forzar fricción por lado en pb. Por defecto depende del mercado.")
    for p in (r,demo):
        p.add_argument("--diario",type=Path,required=p is r,help="Archivo nuevo JSONL")
    a = ap.parse_args()
    if a.tarea=="demo":
        datos,decisor,kwargs,modo = ejemplo(),Guion(),{},"DEMO GUIONADA"
        if a.exportar:
            escribir_csv(datos,a.exportar)
    else:
        datos = cargar(a.csv)
        if a.modelo:
            if not a.max_llamadas:
                ap.error("Especificá --max-llamadas para limitar el consumo")
            decisor = agente.Codex(a.modelo,a.max_llamadas,agente.Grabacion(a.continuar) if a.continuar else None)
            modo = "MODELO "+a.modelo
        else:
            if a.continuar or a.max_llamadas:
                ap.error("Continuar o limitar consultas exige --modelo")
            decisor = agente.Grabacion(a.grabacion)
            modo = "GRABACIÓN"
        kwargs = dict(cada=a.cada,hasta=a.hasta,offset=a.offset,friccion_pb=a.friccion_pb)
    archivo = a.diario.open("x",encoding="utf-8") if a.diario else None
    try:
        m = simular(datos,decisor,**kwargs)
        resumen = dict(modo=modo,**m.resumen())
        if isinstance(decisor,agente.Codex):
            resumen.update(consultas_codex=decisor.usadas)
        if archivo:
            for fila in [dict(tipo="CONFIG",modo=modo,opciones=kwargs),*m.eventos,dict(tipo="RESUMEN",**resumen)]:
                print(json.dumps(fila,ensure_ascii=False),file=archivo)
        print(json.dumps(resumen,indent=2,ensure_ascii=False))
        return 2 if m.estado in ("INTERRUMPIDO","DECISIONES_AGOTADAS") else 0
    finally:
        if archivo:
            archivo.close()


if __name__=="__main__":
    try:
        sys.exit(main())
    except (ValueError,RuntimeError,OSError,agente.ErrorCodex,DecimalException,csv.Error,TypeError) as error:
        sys.exit(f"No se completó el ensayo. {error}")
