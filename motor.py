"""Replay de precios de marca, exclusivamente en memoria. Sin adaptador de órdenes."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal as D, ROUND_DOWN
import csv
from instrumentos import ficha, PB

INICIO = D("5000")
PISO = D("4750")
OBJETIVOS = tuple(map(D, ("250","400","500","750","950")))
PREMIOS = tuple(map(D, ("0","112.50","337.50","1350","6525")))
DIA = 86400
PLAZO = 30 * DIA
RIESGO = D("10")
CORTE_DIA = D("30")
RESERVA = D("25")
NOTIONAL_MAX = D("2500")
COMISION = D("0.0003")     # cripto, por ejecución
SWAP = D("0.0003") / 24    # cripto, por hito horario
VENTANA = 30
CAMPOS = ["utc","mercado","o","h","l","c"]


def fecha(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def leer_fecha(s):
    return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())


def moneda(x):
    return str(x.quantize(D("0.01")))


@dataclass(frozen=True)
class Vela:
    o: D
    h: D
    l: D
    c: D

    def __post_init__(self):
        if not all(x.is_finite() and D("1e-12") <= x <= D("1e12")
                   for x in (self.o, self.h, self.l, self.c)):
            raise ValueError("Precio inválido")
        if not (self.l <= min(self.o,self.c) <= max(self.o,self.c) <= self.h):
            raise ValueError("OHLC inconsistente")

    def datos(self):
        return [str(x) for x in (self.o,self.h,self.l,self.c)]


def cargar(ruta):
    """Rechazar datos incompletos antes de invocar un modelo."""
    datos = {}
    with open(ruta, encoding="utf-8-sig", newline="") as f:
        r = csv.DictReader(f)
        if r.fieldnames != CAMPOS:
            raise ValueError("Columnas esperadas: " + ",".join(CAMPOS))
        anterior = None
        for row in r:
            t = leer_fecha(row["utc"])
            s = row["mercado"]
            if None in row or t % 60 or (anterior is not None and t < anterior):
                raise ValueError(f"Orden temporal o fila inválida en {r.line_num}")
            ficha(s)
            if s in datos.setdefault(t,{}):
                raise ValueError("Vela repetida")
            datos[t][s] = Vela(*(D(row[k]) for k in CAMPOS[2:]))
            anterior = t
    if len(datos) <= VENTANA:
        raise ValueError("Se necesitan al menos 31 minutos completos")
    inicio = next(iter(datos))
    if len(datos[inicio]) > 32:
        raise ValueError("Máximo de 32 mercados en este piloto")
    for i,(t,bloque) in enumerate(datos.items()):
        if t != inicio + i*60 or bloque.keys() != datos[inicio].keys():
            raise ValueError("Hay huecos o cambia el universo de mercados")
    return datos


@dataclass
class Posicion:
    simbolo: str
    signo: int
    cantidad: D
    entrada: D
    stop: D
    toma: D
    saldo_previo: D


class Motor:
    def __init__(self, inicio, hasta=4, offset=0, friccion_pb=None):
        if hasta not in (2,3,4,5) or offset not in range(0,60,10) or (friccion_pb is not None and not 0 <= friccion_pb <= 100):
            raise ValueError("Configuración inválida")
        self.hasta, self.offset = hasta, offset
        self.friccion_fija = None if friccion_pb is None else D(friccion_pb)*PB
        self.estado = "EN_CURSO"
        self.premio = D(0)
        self.eventos = []
        self.costos = {"comision":D(0),"swap":D(0),"friccion":D(0)}
        self.cierres = 0
        self.rechazos = 0
        self.ambiguas = 0
        self.menor_margen = INICIO - PISO
        self.ultimo_t = None
        self._nivel(1,inicio)

    @property
    def meta(self):
        return INICIO + OBJETIVOS[self.nivel-1]

    def anotar(self,t,tipo,**campos):
        self.eventos.append(dict(utc=fecha(t),nivel=self.nivel,tipo=tipo,**campos))

    def _nivel(self,n,t):
        self.nivel = n
        self.vence = t + PLAZO
        self.dia = t // DIA
        self.base_dia = self.saldo = self.equity = INICIO
        self.pos = None
        self.racha = 0
        self.pausa = False
        self.anotar(t,"INICIO_NIVEL",vence=fecha(self.vence),meta=str(self.meta))

    def friccion(self,s):
        return ficha(s).friccion if self.friccion_fija is None else self.friccion_fija

    def contexto(self,t,mercados=()):
        tarifas = {}
        for s in sorted(mercados):
            inst = ficha(s)
            tarifas[s] = dict(clase=inst.clase,fuente=inst.proveedor,
                              comision_pb_por_lado=str(inst.comision/PB),
                              friccion_pb_por_lado=str(self.friccion(s)/PB),
                              swap_pb_por_hora=str(inst.swap/PB))
        p = self.pos
        return dict(nivel=self.nivel, meta=str(self.meta), piso=str(PISO),
                    minutos_restantes=(self.vence-t)//60, equity=moneda(self.equity),
                    margen=moneda(self.equity-PISO), racha_perdidas=self.racha,
                    resultado_dia=moneda(self.equity-self.base_dia),
                    riesgo_tope_usd=str(RIESGO), costos_por_mercado=tarifas,
                    posicion=None if p is None else dict(mercado=p.simbolo,
                    lado="LONG" if p.signo==1 else "SHORT", entrada=str(p.entrada),
                    cantidad=str(p.cantidad),stop=str(p.stop),objetivo=str(p.toma)))

    def _equity(self,marca):
        p = self.pos
        return self.saldo if p is None else self.saldo+p.signo*p.cantidad*(marca-p.entrada)

    def _margen(self,valor):
        self.menor_margen = min(self.menor_margen,valor-PISO)

    def _ejecutar(self,marca,signo,q,s):
        precio = marca*(1+signo*self.friccion(s))
        fee = precio*q*ficha(s).comision
        self.costos["comision"] += fee
        self.costos["friccion"] += abs(precio-marca)*q
        self.saldo -= fee
        return precio

    def _rechazo(self,t,motivo):
        self.rechazos += 1
        self.anotar(t,"VETO",motivo=motivo)

    def _abrir(self,t,d,velas):
        s = d["mercado"]
        if self.pausa or self.pos is not None or s not in velas:
            self._rechazo(t,"pausa, posición abierta o mercado fuera del universo")
            return
        signo = 1 if d["accion"]=="LONG" else -1
        marca = velas[s].o
        stop = marca*(1-signo*D(d["stop_pb"])*PB)
        toma = marca*(1+signo*D(d["objetivo_pb"])*PB)
        entrada = marca*(1+signo*self.friccion(s))
        salida = stop*(1-signo*self.friccion(s))
        costo_unidad = abs(salida-entrada)+(entrada+salida)*ficha(s).comision+marca*ficha(s).swap
        toma_neta = toma*(1-signo*self.friccion(s))
        if signo*(toma_neta-entrada) <= (entrada+toma_neta)*ficha(s).comision+marca*ficha(s).swap:
            self._rechazo(t,"objetivo insuficiente tras costos")
            return
        margen = min(RIESGO,self.saldo-PISO-RESERVA,self.saldo-self.base_dia+CORTE_DIA)
        if margen < 1:
            self._rechazo(t,"margen de riesgo insuficiente")
            return
        q = min(margen/costo_unidad,NOTIONAL_MAX/entrada).quantize(D("0.00000001"),rounding=ROUND_DOWN)
        if q <= 0:
            self._rechazo(t,"cantidad nula")
            return
        previo = self.saldo
        precio = self._ejecutar(marca,signo,q,s)
        self.pos = Posicion(s,signo,q,precio,stop,toma,previo)
        self.anotar(t,"ENTRADA",mercado=s,lado=d["accion"],cantidad=str(q),
                    precio=str(precio),stop=str(stop),objetivo=str(toma),
                    riesgo_estimado=str(q*costo_unidad))

    def _cerrar(self,t,marca,motivo):
        p = self.pos
        precio = self._ejecutar(marca,-p.signo,p.cantidad,p.simbolo)
        self.saldo += p.signo*p.cantidad*(precio-p.entrada)
        pnl = self.saldo - p.saldo_previo
        self.pos = None
        self.equity = self.saldo
        self._margen(self.saldo)
        self.cierres += 1
        self.racha = self.racha+1 if pnl < 0 else 0
        if self.racha >= 3 or self.saldo <= self.base_dia-CORTE_DIA:
            self.pausa = True
        self.anotar(t,"SALIDA",mercado=p.simbolo,motivo=motivo,precio=str(precio),
                    pnl=str(pnl),saldo=str(self.saldo))

    def _fin(self,t,estado):
        self.estado = estado
        self.anotar(t,estado,premio=str(self.premio))

    def _pasar(self,t):
        self.anotar(t,"NIVEL_SUPERADO",premio_disponible=str(PREMIOS[self.nivel-1]))
        if self.nivel == self.hasta:
            self.premio = PREMIOS[self.nivel-1]
            self._fin(t,"META_FINAL" if self.nivel==5 else "COBRO_SIMULADO")
        else:
            # Elección hipotética de la política de ensayo, fuera del control del modelo.
            self._nivel(self.nivel+1,t+60)

    def _control(self,t,marca,cierre=False,equity_barrera=None):
        """Evalúa marca observada. Un salto puede sobrepasar el stop y el piso."""
        p = self.pos
        self.equity = self._equity(marca) if equity_barrera is None else equity_barrera
        self._margen(self.equity)
        if self.equity <= PISO:
            motivo = "PISO"
        elif self.equity >= self.meta:
            motivo = "META"
        elif self.equity <= PISO+RESERVA:
            motivo = "RESERVA"
        elif self.equity <= self.base_dia-CORTE_DIA:
            motivo = "CORTE_DIA"
        elif p.signo*(marca-p.stop) <= 0:
            motivo = "STOP"
        elif p.signo*(marca-p.toma) >= 0:
            motivo = "OBJETIVO"
        elif cierre:
            motivo = "MODELO"
        else:
            return False
        self._cerrar(t,marca,motivo)
        if motivo == "PISO" or self.saldo <= PISO:
            self._fin(t,"PISO")
        elif motivo == "META":
            self._pasar(t)
        elif motivo == "RESERVA" or self.saldo <= PISO+RESERVA:
            self._fin(t,"CORTE_INTERNO")
        elif motivo=="CORTE_DIA":
            self.pausa = True
        return True

    def _intraminuto(self,t,v):
        p = self.pos
        # Trayectoria adversa primero. Si hay dos salidas posibles se deja constancia.
        malo,bueno = (v.l,v.h) if p.signo==1 else (v.h,v.l)
        px = lambda eq: p.entrada+p.signo*(eq-self.saldo)/p.cantidad
        corte = max(PISO+RESERVA,self.base_dia-CORTE_DIA)
        # La marca exacta al invertir el PnL puede requerir decimales infinitos.
        # Conservamos explícitamente la equity de cada barrera calculada.
        proteccion_primero = self._equity(p.stop) <= corte
        meta_primero = self._equity(p.toma) >= self.meta
        mal = px(corte) if proteccion_primero else p.stop
        bien = px(self.meta) if meta_primero else p.toma
        toca_mal = p.signo*(malo-mal)<=0
        toca_bien = p.signo*(bueno-bien)>=0
        if toca_mal and toca_bien:
            self.ambiguas += 1
            self.anotar(t,"AMBIGUA",politica="adversa primero")
        if toca_mal:
            self._control(t,mal,equity_barrera=corte if proteccion_primero else None)
            return
        self._margen(self._equity(malo))
        if toca_bien:
            self._control(t,bien,equity_barrera=self.meta if meta_primero else None)
            return
        self._control(t,v.c)

    def paso(self,t,velas,decision=None):
        if self.estado != "EN_CURSO":
            raise ValueError("Desafío terminado")
        if self.ultimo_t is not None and t != self.ultimo_t+60:
            raise ValueError("Tiempo no consecutivo")
        self.ultimo_t = t
        if t >= self.vence:
            if self.pos:
                self._cerrar(t,velas[self.pos.simbolo].o,"VENCIMIENTO")
            self._fin(t,"VENCIMIENTO")
            return
        if t//DIA != self.dia:
            self.dia,self.base_dia,self.racha,self.pausa = t//DIA,self.equity,0,False
        if self.pos:
            p = self.pos
            m = velas[p.simbolo].o
            if (t//60)%60 == self.offset:
                cargo = m*p.cantidad*ficha(p.simbolo).swap
                self.saldo -= cargo
                self.costos["swap"] += cargo
                self.anotar(t,"SWAP",importe=str(cargo))
            if self._control(t,m, bool(decision and decision["accion"]=="CERRAR")):
                return
        elif decision and decision["accion"] in ("LONG","SHORT"):
            self._abrir(t,decision,velas)
            if self.pos and self._control(t,velas[self.pos.simbolo].o):
                return
        if self.pos:
            self._intraminuto(t,velas[self.pos.simbolo])
        if self.estado=="EN_CURSO" and t+60 >= self.vence:
            if self.pos:
                self._cerrar(t,velas[self.pos.simbolo].c,"VENCIMIENTO")
            self._fin(t+60,"VENCIMIENTO")

    def resumen(self):
        return dict(estado=self.estado if self.estado!="EN_CURSO" else "DATOS_AGOTADOS",
                    nivel=self.nivel, premio_simulado_usd=moneda(self.premio),
                    equity_usd=moneda(self.equity),posicion_abierta=bool(self.pos),
                    menor_distancia_al_piso_usd=moneda(self.menor_margen),
                    operaciones_cerradas=self.cierres,vetos=self.rechazos,
                    minutos_ambiguos=self.ambiguas,
                    costos_usd={k:moneda(v) for k,v in self.costos.items()})
