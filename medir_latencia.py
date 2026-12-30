"""Compara los tiempos del piloto manual 0.3 y del escáner con las mismas entradas.

Todo es simulado: mismo mercado inventado, mismas demoras de red y mismo modelo falso.
No abre conexiones, no usa credenciales y no consulta a Codex. Mide tiempos de datos y
de respuesta. No mide rentabilidad y una mejora de latencia no la implica.

    python -B medir_latencia.py
    python -B medir_latencia.py --ciclos 96 --respuesta 34
"""
import argparse
from contextlib import redirect_stdout
from io import StringIO
import json
import random
import statistics
from unittest.mock import patch

import agente
import instrumentos
from motor import leer_fecha
import piloto
import simulacion

INICIO = 1798200012
PLAZO = 59


class CanalAnterior:
    """El canal del piloto 0.3: un pedido de histórico por mercado y por minuto."""

    def __init__(self, mercado, reloj):
        self.mercado, self.reloj, self.pedido, self.n = mercado, reloj, None, 0

    def send(self, texto):
        self.pedido = json.loads(texto)

    def recv(self, timeout):
        q = self.pedido
        self.n += 1
        if q["method"] == "ping":
            self.reloj.avanzar(0.06)
            return json.dumps(dict(op="res", id=q["id"], result=int(self.reloj.ahora() * 1000)))
        x = q["payload"]
        simbolo = self.mercado.por_clave[(x["provider"], x["symbol"])]
        self.reloj.avanzar(self.mercado.demora(simbolo, self.n))        # misma red que el método nuevo
        velas = []
        for ms in range(x["startTime"], x["endTime"], 60000):
            v = self.mercado.vela(simbolo, ms // 1000)
            velas.append(dict(provider=x["provider"], symbol=x["symbol"], openTime=ms, interval="1m",
                              open=str(v[0]), high=str(v[1]), low=str(v[2]), close=str(v[3]), isFinal=True))
        return json.dumps(dict(op="res", id=q["id"], result=velas))


def _respuestas(respuesta, semilla):
    """Demora de cada respuesta del modelo. Un número fijo o un intervalo (mínimo, máximo)."""
    if isinstance(respuesta, (int, float)):
        return lambda n: respuesta
    return lambda n: round(random.Random(f"{semilla}:{n}").uniform(*respuesta), 1)


def _resumir(nombre, inicios, finales, descartes, consultas, frio, cobertura, nota=""):
    estable_i, estable_f = inicios[1:] or inicios, finales[1:] or finales
    p95 = lambda xs: round(sorted(xs)[max(0, -(-len(xs) * 95 // 100) - 1)], 2) if xs else None
    med = lambda xs: round(statistics.median(xs), 2) if xs else None
    return dict(metodo=nombre, consultas=consultas, descartes=descartes,
                descartes_pct=round(100 * descartes / consultas, 1) if consultas else None,
                arranque_en_frio_s=None if frio is None else round(frio, 1),
                inicio_mediana_s=med(estable_i), inicio_p95_s=p95(estable_i),
                recepcion_mediana_s=med(estable_f), recepcion_p95_s=p95(estable_f),
                margen_mediano_s=None if not estable_f else round(PLAZO - statistics.median(estable_f), 2),
                cobertura_pct=cobertura, nota=nota)


def anterior(n, ciclos, respuesta, red_ms=(60, 250), semilla=7):
    """Corre el piloto manual real con hasta n mercados sobre el mercado simulado."""
    crudos = simulacion.catalogo_simulado(n)
    reloj = simulacion.Reloj(INICIO)
    mercado = simulacion.Mercado(crudos, INICIO, semilla, red_ms=red_ms)
    # Nombres del piloto manual: los dos índices por su nombre local y el resto por su código.
    nombres = tuple({"composite": "NAS100", "hyperliquid": "SP500"}.get(c["provider"], c["coin"]) for c in crudos)
    modelo = simulacion.Guion([(agente.propuesta(motivo="Medición"), _respuestas(respuesta, semilla))], reloj,
                              maximo=ciclos, nombre="medicion")
    eventos, error = [], ""
    try:
        with patch("datos.time.sleep", side_effect=reloj.avanzar), redirect_stdout(StringIO()):
            piloto.observar(CanalAnterior(mercado, reloj), modelo, eventos.append, ciclos, reloj.ahora,
                            reloj.avanzar, nombres)
    except ValueError as exc:
        error = str(exc)
    decisiones = [e for e in eventos if e["tipo"] == "DECISION"]
    ref = [leer_fecha(d["utc"]) for d in decisiones]
    inicios = [t - r for t, r in zip(modelo.inicios, ref)]
    demora = _respuestas(respuesta, semilla)
    finales = [i + demora(k + 1) for k, i in enumerate(inicios)]
    descartes = sum(e["tipo"] == "DESCARTADA" for e in eventos)
    frio = modelo.inicios[0] - INICIO if modelo.inicios else None
    return _resumir("anterior 0.3", inicios, finales, descartes, modelo.usadas, frio,
                    100.0 if not error else 0.0, error)


def nuevo(n, ciclos, respuesta, red_ms=(60, 250), semilla=7):
    """Corre el piloto con escáner sobre el mismo mercado y las mismas demoras."""
    mo = simulacion.Montaje(n, INICIO, red_ms=red_ms, semilla=semilla)
    modelo = simulacion.Guion([(agente.propuesta(motivo="Medición"), _respuestas(respuesta, semilla))], mo.reloj,
                              maximo=ciclos, nombre="medicion")
    error = ""
    try:
        r = mo.correr(modelo, ciclos)
    except ValueError as exc:
        r, error = None, str(exc)
    finally:
        instrumentos.REGISTRO.clear()
    tiempos = [d["tiempos"] for d in mo.de("DECISION")]
    frio = modelo.inicios[0] - INICIO if modelo.inicios else None
    cobertura = r["escaner"]["cobertura_promedio_pct"] if r else 0.0
    datos = dict(historiales=len(mo.servidor.historiales), rechazos_de_cuota=mo.servidor.rechazos_cuota,
                 libros=mo.servidor.max_libros, abstenciones=len(mo.de("ABSTENCION")))
    salida = _resumir("escáner", [t["codex_inicio_s"] for t in tiempos], [t["codex_fin_s"] for t in tiempos],
                      len(mo.de("DESCARTADA")), modelo.usadas, frio, cobertura, error)
    salida.update(datos)
    return salida


def comparar(n=8, ciclos=6, respuesta=34, red_ms=(60, 250)):
    return dict(mercados=n, ciclos=ciclos, respuesta_s=respuesta, red_ms=list(red_ms),
                anterior=anterior(n, ciclos, respuesta, red_ms), nuevo=nuevo(n, ciclos, respuesta, red_ms))


def tabla(casos):
    filas = [("Mercados", "Respuesta", "Red med./p95", "Método", "Consultas", "Tardías", "Inicio med.", "Inicio p95",
              "Recep. med.", "Recep. p95", "Margen", "Cobertura", "Arranque")]
    for c in casos:
        for clave in ("anterior", "nuevo"):
            m = c[clave]
            s = lambda x, u="": "sin dato" if x is None else f"{x}{u}"
            r = c["respuesta_s"]
            respuesta = f"{r:g} s" if isinstance(r, (int, float)) else f"{r[0]:g} a {r[1]:g} s"
            red = f"{c['red_ms'][0]}/{c['red_ms'][1]} ms"
            filas.append((str(c["mercados"]), respuesta, red, m["metodo"], str(m["consultas"]),
                          f"{m['descartes']} ({s(m['descartes_pct'], ' %')})", s(m["inicio_mediana_s"], " s"),
                          s(m["inicio_p95_s"], " s"), s(m["recepcion_mediana_s"], " s"),
                          s(m["recepcion_p95_s"], " s"), s(m["margen_mediano_s"], " s"),
                          s(m["cobertura_pct"], " %"), s(m["arranque_en_frio_s"], " s")))
    anchos = [max(len(f[i]) for f in filas) for i in range(len(filas[0]))]
    lineas = ["  ".join(x.ljust(a) for x, a in zip(f, anchos)) for f in filas]
    notas = [f"  {c['mercados']} mercados, método {c[k]['metodo']}: {c[k]['nota']}" for c in casos
             for k in ("anterior", "nuevo") if c[k]["nota"]]
    return "\n".join(lineas + (["", "Corridas que no completaron:"] + notas if notas else []))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ciclos", type=int, choices=(6, 96), default=6)
    p.add_argument("--respuesta", type=float, default=34, help="Segundos de la respuesta simulada del modelo.")
    p.add_argument("--json", action="store_true", help="Imprimir los resultados como JSON.")
    a = p.parse_args(argv)
    casos = [comparar(3, a.ciclos, a.respuesta), comparar(8, a.ciclos, a.respuesta),
             comparar(8, a.ciclos, (20, 45)), comparar(8, a.ciclos, a.respuesta, (300, 1500)),
             comparar(32, a.ciclos, a.respuesta), comparar(70, a.ciclos, a.respuesta)]
    if a.json:
        print(json.dumps(casos, ensure_ascii=False, indent=2))
        return 0
    print("MEDICIÓN SIMULADA   |   Sin red, sin credenciales y sin consultas a Codex")
    print("Inicio y recepción se miden desde el cierre de referencia, en operación estable")
    print(f"(se excluye la primera consulta). Plazo de aplicación: {PLAZO} s. Ciclos por corrida: {a.ciclos}.\n")
    print(tabla(casos))
    print("\nEl método anterior admite hasta 8 mercados en el menú. Con más, la tanda de histórico")
    print("no entra en un minuto. Estos tiempos no dicen nada sobre la rentabilidad.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
