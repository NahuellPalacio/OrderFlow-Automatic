"""Piloto con escáner automático. Solo simulación local: no hay ningún camino de órdenes.

El escáner ordena los mercados y arma la lista. Codex decide si entra, en cuál y en qué
dirección, o si espera. El motor de la versión 0.3 conserva una sola posición, el tamaño,
los topes y las salidas: este módulo no cambia ninguna de esas reglas.

Cada minuto: instantánea inmutable, paso del motor sobre la vela recién cerrada y ranking.
Cada 15 minutos: una sola consulta conjunta con hasta cinco candidatos. La propuesta se
aplica en la apertura del minuto siguiente a su recepción, igual que en el piloto manual.
"""
import time

import agente
import escaner
from motor import Motor, Vela, fecha
import piloto

ESQUEMA = "0.4-escaner"
INTERVALO = piloto.INTERVALO
PLAZO = 59          # segundos desde el cierre de referencia para recibir la respuesta
NOTA = ("Orden por condiciones de ejecución y movimiento reciente. No indica dirección ni "
        "probabilidad de éxito. movimiento_por_minuto_pb es la mediana del rango de cada una de "
        "las últimas {n} velas de 1 minuto: no es el recorrido de una operación, que puede durar "
        "varios minutos. Podés elegir cualquiera de la lista o esperar.")


def contexto(m, corte, observaciones, ranking, enviados, aj):
    """Lo que ve Codex: cuenta, velas de la lista exacta y el resumen del escáner."""
    velas = {s: [[str(x) for x in v[1:]] for v in observaciones[s].velas[-aj.velas_requeridas:]]
             for s in enviados}
    resumen = []
    for f in ranking.aptos[:aj.candidatos]:
        resumen.append(dict(mercado=f.simbolo, puesto=f.puesto, puntaje=round(float(f.puntaje), 4),
                            movimiento_por_minuto_pb=round(float(f.movimiento_pb), 3),
                            profundidad_usd=round(float(f.profundidad_usd)),
                            spread_pb=round(float(f.spread_pb), 3),
                            costo_estimado_pb=round(float(f.costo_pb), 3)))
    return {"cuenta": m.contexto(corte, enviados), "intervalo_minutos": 1,
            "formato": "apertura, máximo, mínimo, cierre", "mercados": velas,
            "escaner": {"formula": escaner.VERSION, "nota": NOTA.format(n=aj.velas_movimiento),
                        "candidatos": resumen}}


def _enviados(ranking, simbolos):
    """Lista exacta de la consulta, con los valores que tenía cada mercado en ese corte."""
    lista = []
    for s in simbolos:
        f = ranking.fila(s)
        r = lambda x, d: None if x is None else round(float(x), d)
        lista.append(dict(simbolo=s, id=f.id, puesto=f.puesto, puntaje=r(f.puntaje, 4), estado=f.estado,
                          mov_pb=r(f.movimiento_pb, 3), prof_usd=r(f.profundidad_usd, 0),
                          spread_pb=r(f.spread_pb, 3), costo_pb=r(f.costo_pb, 3), motor_pb=r(f.motor_pb, 3),
                          marca=None if f.marca is None else str(f.marca)))
    return lista


class _Cortes:
    """Calcula el ranking de cada corte y escribe sus eventos. Lo usan el piloto y el reconocimiento."""

    def __init__(self, fuente, registro, aj, base, monotono, avisar):
        self.fuente, self.registro, self.aj, self.base = fuente, registro, aj, base
        self.monotono, self.avisar = monotono, avisar
        self.etapa_escrita = None
        self.con_contexto = set()
        self.cortes = self.aptos_total = 0
        self.cobertura_total = 0.0

    def presentar(self, inicio, modelo, ciclos, sesion, origen_catalogo, frio):
        self.registro(dict(tipo="COMIENZO", utc=fecha(inicio), modelo=modelo,
                           mercados=[x.simbolo for x in self.fuente.aptos], consultas_maximas=ciclos,
                           objetivo_nivel=4, solo_simulacion=True, modo="escaner", esquema=ESQUEMA, sesion=sesion))
        self.registro(dict(tipo="ESCANER", **self.base, formula=escaner.VERSION, ajustes=self.aj.datos(),
                           catalogo=origen_catalogo or {}, arranque_en_frio_s=round(frio, 3),
                           columnas=list(escaner.COLUMNAS),
                           instrumentos=[x.datos() for x in self.fuente.mercados]))

    def publicar(self, k, corte, obs, llegada, posicion, nivel=None, equity=None):
        aj, base, fuente = self.aj, self.base, self.fuente
        t0 = self.monotono()
        ranking = escaner.clasificar(obs.values(), corte, aj)
        ranking_ms = (self.monotono() - t0) * 1000
        estado = fuente.estado()
        aptos = ranking.aptos
        self.cortes += 1
        self.aptos_total += len(aptos)
        self.cobertura_total += 100 * len(aptos) / max(1, estado["aptos_catalogo"])
        nuevos = [f.simbolo for f in ranking.filas if f.etapa == 2 and f.simbolo not in self.con_contexto
                  and escaner.ventana(obs[f.simbolo].velas, corte, aj.velas_requeridas)[0]]
        if nuevos:
            self.con_contexto.update(nuevos)
            ventanas = {s: [[str(x) for x in v[1:]] for v in obs[s].velas[-aj.velas_requeridas:]] for s in nuevos}
            if k == 0:
                self.registro(dict(tipo="CONTEXTO_INICIAL", mercados=ventanas))
            else:
                self.registro(dict(tipo="HISTORIAL", **base, utc=fecha(corte),
                                   desde=fecha(corte - aj.velas_requeridas * 60), mercados=ventanas))
        marca = (tuple(fuente.etapa2), estado["sin_cobertura"], estado["reconexiones"])
        if self.etapa_escrita != marca:
            self.etapa_escrita = marca
            liviana = [[f.simbolo, None if f.movimiento_pb is None else round(float(f.movimiento_pb), 3),
                        None if f.marca is None else str(f.marca), f.motivo]
                       for f in ranking.filas if f.etapa == 1 and f.estado != "catalogo"]
            self.registro(dict(tipo="COBERTURA", **base, utc=fecha(corte), corte=fecha(corte), **estado,
                               etapa2_simbolos=list(fuente.etapa2), liviana=liviana))
        self.registro(dict(tipo="RANKING", **base, utc=fecha(corte), corte=fecha(corte),
                           formula=escaner.VERSION, aptos=len(aptos),
                           evaluados=sum(f.etapa == 2 for f in ranking.filas),
                           top=[f.simbolo for f in ranking.candidatos()], posicion=posicion,
                           datos_s=round(llegada - corte, 3), ranking_ms=round(ranking_ms, 3),
                           filas=ranking.datos()))
        if k % 5 == 0:
            cuenta = "" if nivel is None else f" | Nivel {nivel} | Equity USD {equity:.2f}"
            self.avisar(f"{fecha(corte)} | Escáner | Aptos {len(aptos)} de {estado['aptos_catalogo']} | "
                        f"Top {', '.join(f.simbolo for f in ranking.candidatos()) or 'sin candidatos'}{cuenta}")
        return ranking, ranking_ms

    def resumen(self):
        n = max(1, self.cortes)
        return dict(formula=escaner.VERSION, cortes=self.cortes, aptos_promedio=round(self.aptos_total / n, 2),
                    cobertura_promedio_pct=round(self.cobertura_total / n, 2), **self.fuente.estado())


def reconocer(fuente, registro, minutos=5, reloj=time.time, monotono=time.monotonic, ajustes=None,
              sesion=None, origen_catalogo=None, avisar=print):
    """Cobertura y ranking sin IA ni cartera. No consulta a Codex y no simula operaciones."""
    if not 1 <= minutos <= 60:
        raise ValueError("Elegí de 1 a 60 minutos de reconocimiento")
    aj = ajustes or fuente.aj
    fuente.comprobar_reloj()
    frio = monotono()
    inicio = fuente.preparar()
    cortes = _Cortes(fuente, registro, aj, dict(v=1, sesion=sesion), monotono, avisar)
    cortes.presentar(inicio, None, 0, sesion, origen_catalogo, monotono() - frio)
    for k in range(minutos):
        corte = inicio + 60 * k
        fuente.esperar(corte + aj.gracia_s)
        llegada = reloj()
        if llegada >= corte + 60:
            raise ValueError("Reloj o datos fuera de plazo. Se detuvo el reconocimiento.")
        cortes.publicar(k, corte, fuente.instantanea(corte), llegada, None)
    r = dict(tipo="RESUMEN", estado="ESCANER_OK", consultas=0, modo="escaner", sesion=sesion,
             hasta_utc=fecha(inicio + 60 * (minutos - 1)), mercados=[x.simbolo for x in fuente.aptos],
             escaner=cortes.resumen())
    registro(r)
    return r


def observar(fuente, modelo, registro, ciclos=6, reloj=time.time, monotono=time.monotonic,
             ajustes=None, sesion=None, origen_catalogo=None, avisar=print):
    """Recorre los cortes de un ensayo. Devuelve el resumen final."""
    if ciclos not in (1, 6, 96) or modelo.maximo != ciclos:
        raise ValueError("Configuración de consultas inválida")
    aj = ajustes or fuente.aj
    fuente.comprobar_reloj()
    frio = monotono()
    inicio = fuente.preparar()
    frio = monotono() - frio
    m = Motor(inicio, hasta=4)
    base = dict(v=1, sesion=sesion)
    cortes = _Cortes(fuente, registro, aj, base, monotono, avisar)
    cortes.presentar(inicio, modelo.modelo, ciclos, sesion, origen_catalogo, frio)

    cursor = 0              # eventos del motor ya escritos
    cola = None             # propuesta en espera de su minuto de aplicación
    previo = None           # ranking del corte anterior
    consultas = abstenciones = descartes = vetos = operacion = 0

    def escribir_motor(consulta):
        nonlocal cursor, operacion
        for e in m.eventos[cursor:]:
            e = dict(e)
            if e["tipo"] == "ENTRADA":
                operacion += 1
            if e["tipo"] in ("ENTRADA", "SALIDA", "SWAP", "AMBIGUA"):
                e["operacion"] = operacion
            if consulta is not None and e["tipo"] in ("ENTRADA", "VETO", "SALIDA"):
                e["consulta"] = consulta
            if e["tipo"] == "VETO":
                e["origen"] = "motor"
            registro(e)
        cursor = len(m.eventos)

    def resumen(final):
        r = m.resumen()
        if m.estado == "EN_CURSO":
            r["estado"] = final
        r.update(tipo="RESUMEN", consultas=modelo.usadas, modo="escaner", sesion=sesion,
                 escaner=dict(consultas=consultas, abstenciones=abstenciones, descartes=descartes,
                              vetos_escaner=vetos, **cortes.resumen()))
        registro(r)
        return r

    for k in range(1 if ciclos == 1 else ciclos * INTERVALO + 1):
        if m.estado != "EN_CURSO":
            break
        corte = inicio + 60 * k
        posicion = m.pos.simbolo if m.pos else None
        fuente.esperar(corte + aj.gracia_s)
        llegada = reloj()
        if llegada >= corte + 60:
            raise ValueError("Reloj o datos fuera de plazo. Se detuvo la simulación.")
        marca_mono = monotono() - (llegada - corte)      # reloj monotónico en el cierre de referencia
        obs = fuente.instantanea(corte, posicion)

        # 1. Motor: la vela que acaba de cerrar. Las protecciones no dependen del modelo.
        if k:
            barra = corte - 60
            barras = {s: Vela(*o.velas[-1][1:]) for s, o in obs.items()
                      if o.mercado.apto and o.velas and o.velas[-1][0] == barra}
            if posicion and posicion not in barras:
                registro(dict(tipo="INCIDENTE", **base, utc=fecha(barra), corte=fecha(corte), mercado=posicion,
                              clase="sin_precio_de_posicion",
                              detalle="Falta la vela de marca del instrumento con posición. "
                                      "Entradas bloqueadas. Se intenta reparar con histórico."))
                if not fuente.reparar(posicion, barra, corte, corte + 45):
                    registro(dict(tipo="INCIDENTE", **base, utc=fecha(barra), corte=fecha(corte), mercado=posicion,
                                  clase="sin_recuperacion",
                                  detalle="No se pudo verificar el precio. Se interrumpe sin inventar una salida."))
                    raise ValueError("Falta el precio de la posición. Se detuvo la simulación.")
                obs = fuente.instantanea(corte, posicion)
                barras[posicion] = Vela(*obs[posicion].velas[-1][1:])
                registro(dict(tipo="RECUPERACION", **base, utc=fecha(barra), corte=fecha(corte), mercado=posicion,
                              detalle="Vela recuperada del histórico de marca."))
            decision = consulta = None
            if cola and cola["aplicacion"] == barra:
                decision, consulta, cola = cola["decision"], cola["consulta"], None
                if decision["accion"] in ("LONG", "SHORT"):
                    s = decision["mercado"]
                    fila = previo.fila(s) if previo else None
                    motivo = None
                    if fila is None or not fila.apto:
                        motivo = "dejó de ser apto antes de aplicar: " + (fila.motivo if fila else "sin datos")
                    elif s not in barras:
                        motivo = "sin vela de marca en el minuto de aplicación"
                    if motivo:
                        # Se registra el veto y no se cambia el mercado de la propuesta.
                        vetos += 1
                        registro(dict(utc=fecha(barra), nivel=m.nivel, tipo="VETO", motivo=motivo,
                                      origen="escaner", mercado=s, consulta=consulta, v=1, sesion=sesion))
                        decision = None
            en_dos = set(fuente.etapa2)
            registro(dict(tipo="MARCAS", utc=fecha(barra),
                          precios={s: v.datos() for s, v in barras.items() if s in en_dos or s == posicion}))
            m.paso(barra, barras, decision)
            escribir_motor(consulta)
            if m.estado != "EN_CURSO":
                break
            posicion = m.pos.simbolo if m.pos else None

        # 2. Ranking del corte, con datos recibidos a tiempo.
        ranking, ranking_ms = cortes.publicar(k, corte, obs, llegada, posicion, m.nivel, m.equity)
        previo = ranking

        # 3. Una consulta conjunta por ciclo como máximo. Nunca por instrumento ni al reconectar.
        if k % INTERVALO or k >= ciclos * INTERVALO:
            continue
        comun = dict(**base, utc=fecha(corte), corte=fecha(corte), nivel=m.nivel)
        if m.pausa:
            abstenciones += 1
            registro(dict(tipo="ABSTENCION", **comun, motivo="pausa del motor hasta el próximo día UTC"))
            continue
        if posicion:
            if escaner.ventana(obs[posicion].velas, corte, aj.velas_requeridas)[0] is None:
                abstenciones += 1
                registro(dict(tipo="ABSTENCION", **comun, mercado=posicion,
                              motivo="ventana incompleta del instrumento con posición: no se consulta"))
                continue
            simbolos = [posicion]
        else:
            simbolos = [f.simbolo for f in ranking.candidatos()]
            if not simbolos:
                abstenciones += 1
                registro(dict(tipo="ABSTENCION", **comun, motivo="sin candidatos aptos: no se consulta a Codex"))
                if ciclos == 1:
                    return resumen("ESCANER_SIN_CANDIDATOS")
                continue
        if not 0 <= reloj() - corte < 60:
            raise ValueError("Ventana vencida. Sincronizá el reloj o reiniciá la prueba.")
        ctx = contexto(m, corte, obs, ranking, simbolos, aj)
        consultas += 1
        consulta = consultas
        inicio_codex = monotono()
        registro(dict(tipo="CONSULTA", **comun, consulta=consulta, con_posicion=bool(posicion),
                      enviados=_enviados(ranking, simbolos), top=[f.simbolo for f in ranking.candidatos()],
                      contexto_sha256=agente.huella(ctx), inicio=fecha(int(reloj())),
                      inicio_s=round(inicio_codex - marca_mono, 3), plazo_s=PLAZO))
        try:
            d = agente.validar(modelo(ctx), ctx)
        except ValueError as error:
            # Fuera de la lista exacta o con formato inválido: cero entradas y la corrida se detiene.
            registro(dict(tipo="DECISION_INVALIDA", **comun, consulta=consulta, motivo=str(error)[:200]))
            raise
        fin_codex = monotono()
        recibido = reloj()
        tiempos = dict(cierre=fecha(corte), datos_s=round(llegada - corte, 3), ranking_ms=round(ranking_ms, 3),
                       codex_inicio_s=round(inicio_codex - marca_mono, 3),
                       codex_s=round(fin_codex - inicio_codex, 3),
                       codex_fin_s=round(fin_codex - marca_mono, 3), plazo_s=PLAZO)
        registro(dict(tipo="DECISION", utc=fecha(corte), recibida=fecha(int(recibido)), nivel=m.nivel,
                      equity=str(m.equity), contexto_sha256=agente.huella(ctx), decision=d,
                      solo_lectura=ciclos == 1, consulta=consulta, corte=fecha(corte),
                      enviados=simbolos, tiempos=tiempos, v=1, sesion=sesion))
        if ciclos == 1:
            return resumen("IA_VERIFICADA")
        aplicacion = corte + 60
        if recibido >= aplicacion - 1 or recibido < corte:
            descartes += 1
            registro(dict(tipo="DESCARTADA", utc=fecha(corte), motivo="Respuesta fuera de plazo",
                          consulta=consulta, v=1, sesion=sesion))
        else:
            cola = dict(aplicacion=aplicacion, decision=d, consulta=consulta)
    return resumen("FIN_DE_PRUEBA")
