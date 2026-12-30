"""Importación optativa de histórico de marcas. Nunca abre una sesión de trading."""
import argparse
from decimal import Decimal as D
import json
import os
from instrumentos import ficha, PRESELECCION
import sys
import time

from ascent import escribir_csv
from motor import Vela, leer_fecha

URL = "wss://api-stream.myfundedperpetuals.com/v1/market-data"


def clave_prueba(clave=None):
    if clave is None:
        clave = os.environ.get("MFP_TEST_KEY","")
    if not clave.startswith("fp_test_") or len(clave)<10 or any(c.isspace() for c in clave):
        raise ValueError("Se requiere MFP_TEST_KEY local de sandbox. Se rechazan claves de desafío.")
    return clave


def procesar(frame,ident,s,desde,hasta):
    if frame.get("op")!="res" or frame.get("id")!=ident or not isinstance(frame.get("result"),list):
        raise ValueError("Respuesta inesperada o error del proveedor. Revisá vigencia, permisos y límites.")
    instrumento = ficha(s)
    velas = {}
    for v in frame["result"]:
        if (v.get("provider")!=instrumento.proveedor or v.get("symbol")!=instrumento.simbolo or v.get("interval")!="1m"
                or v.get("priceKind","mark")!="mark"):
            raise ValueError("Identidad incorrecta")
        ms = v["openTime"]
        if type(ms) is not int or ms%60000:
            raise ValueError("Hora inválida")
        t = ms//1000
        if not desde<=t<hasta:
            continue
        if t in velas or v.get("isFinal") is not True:
            raise ValueError("Vela duplicada o sin cerrar")
        velas[t] = Vela(*(D(str(v[k])) for k in ("open","high","low","close")))
    if len(velas)!=(hasta-desde)//60:
        raise ValueError(f"Faltan marcas de {s}. Verificá la fuente o probá el mercado por separado.")
    return velas


def obtener(ws,mercados,inicio,fin):
    datos = {t:{} for t in range(inicio,fin,60)}
    ident = 0
    for desde in range(inicio,fin,300*60):
        hasta = min(fin,desde+300*60)
        for s in mercados:
            if ident:
                time.sleep(2.1)
            ident += 1
            inst = ficha(s)
            payload = dict(provider=inst.proveedor,symbol=inst.simbolo,interval="1m",limit=(hasta-desde)//60,
                           priceKind="mark",startTime=desde*1000,endTime=hasta*1000-1)
            ws.send(json.dumps(dict(op="req",id=ident,method="candles.history",payload=payload)))
            r = json.loads(ws.recv(timeout=25))
            if r.get("op")=="err":
                raise ValueError(f"La fuente rechazó el histórico de marca de {s}. No se usó otra cotización.")
            for t,v in procesar(r,ident,s,desde,hasta).items():
                datos[t][s] = v
    return datos


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mercados",nargs="+",default=list(PRESELECCION))
    p.add_argument("--desde",help="Apertura UTC inicial en formato AAAA-MM-DDTHH:MM:00Z")
    p.add_argument("--minutos",type=int,default=120)
    p.add_argument("--salida",required=True)
    a = p.parse_args()
    if not 31<=a.minutos<=216030 or not 1<=len(a.mercados)<=32:
        p.error("Elegí de 31 a 216030 minutos y entre 1 y 32 mercados")
    if len(set(a.mercados))!=len(a.mercados):
        p.error("Mercado repetido")
    for mercado in a.mercados:
        ficha(mercado)
    ultimo = (int(time.time())//60-1)*60
    inicio = leer_fecha(a.desde) if a.desde else ultimo-a.minutos*60
    fin = inicio+a.minutos*60
    if inicio%60 or fin>ultimo:
        p.error("Elegí una ventana histórica de minutos cerrados")
    if os.path.exists(a.salida):
        p.error("El archivo ya existe")
    clave = clave_prueba()
    try:
        from websockets.sync.client import connect
    except ImportError:
        sys.exit("Instalá la dependencia opcional de requirements-datos.txt")
    try:
        with connect(URL, additional_headers={"Authorization":"Bearer "+clave},
                     compression="deflate",open_timeout=12,close_timeout=5,proxy=None) as ws:
            datos = obtener(ws,a.mercados,inicio,fin)
    except Exception as e:
        sys.exit("No se completó la importación. "+(str(e) if type(e) is ValueError else type(e).__name__))
    escribir_csv(datos,a.salida)
    print(f"Se guardaron {len(datos)} minutos completos por mercado en {a.salida}")


if __name__=="__main__":
    try:
        main()
    except (ValueError,OSError) as e:
        sys.exit(str(e))
