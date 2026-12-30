"""Contrato común de ejecución y sus dos adaptadores.

La sesión habla siempre con un `Adaptador`. El modo decide cuál:
  · LOCAL      → `AdaptadorLocal`: el motor de v0.3 y sus fills simulados, sin red.
  · SANDBOX, LIVE_READ_ONLY y LIVE → `AdaptadorPlataforma`: el ejecutor y el
    cliente del entorno. Posiciones, fills y saldo salen solo de la plataforma.

Un fill local nunca se mezcla con uno del servidor: cada adaptador usa una
sola fuente y la sesión no cambia de adaptador en marcha.
"""
from decimal import Decimal as D

from instrumentos import PB, ficha
from motor import DIA, Motor, PISO, PLAZO, leer_fecha, moneda

from .formato import dec
from .modos import LOCAL, SANDBOX


class Adaptador:
    """Interfaz que usa `sesion.operar`."""
    modo = None
    simulado = True

    def comenzar(self, t):
        raise NotImplementedError

    @property
    def terminado(self):
        return False

    def admite_consulta(self):
        return True

    def contexto(self, t, historial):
        """Estado de cuenta que recibe el modelo. Misma forma en todos los modos."""
        raise NotImplementedError

    def nivel_y_equity(self):
        raise NotImplementedError

    def registrar(self, decision, t, huella, mercados):
        """Registra la propuesta antes de aplicarla. Devuelve su identificador o None."""
        return None

    def descartar(self, propuesta_id, motivo):
        return None

    def al_abrir(self, t_aplicacion, decision, propuesta_id):
        """Llega la apertura prevista. Los modos externos envían en este momento."""
        return None

    def al_cerrar_vela(self, t, barras, decision):
        """Llega la vela cerrada del minuto `t`. Devuelve los eventos nuevos del simulador."""
        return []

    def sin_modelo(self, motivo):
        return None

    def rotulo(self):
        return ""

    def resumen(self, final):
        raise NotImplementedError


class AdaptadorLocal(Adaptador):
    """LOCAL. Conserva exactamente el motor y los fills simulados de v0.3."""
    modo = LOCAL
    simulado = True

    def __init__(self, hasta=4):
        self.hasta = hasta
        self.m = None
        self._cursor = 0

    def comenzar(self, t):
        self.m = Motor(t, hasta=self.hasta)

    @property
    def terminado(self):
        return self.m.estado != "EN_CURSO"

    def admite_consulta(self):
        return not self.m.pausa

    def contexto(self, t, historial):
        return self.m.contexto(t, historial)

    def nivel_y_equity(self):
        return self.m.nivel, str(self.m.equity)

    def al_cerrar_vela(self, t, barras, decision):
        self.m.paso(t, barras, decision)
        nuevos = self.m.eventos[self._cursor:]
        self._cursor = len(self.m.eventos)
        return nuevos

    def rotulo(self):
        return f"Simulación local | Nivel {self.m.nivel} | Equity USD {self.m.equity:.2f}"

    def resumen(self, final):
        r = self.m.resumen()
        if self.m.estado == "EN_CURSO":
            r["estado"] = final
        return r


class AdaptadorPlataforma(Adaptador):
    """Modos externos. No simula nada: delega en el ejecutor y en la plataforma."""
    simulado = False

    def __init__(self, ejecutor):
        self.ej = ejecutor
        self.modo = ejecutor.modo
        self.propuestas = 0

    def comenzar(self, t):
        return None

    def admite_consulta(self):
        """Con posición el modelo puede mantener o cerrar. Sin posición y bloqueado no se consulta."""
        estado = self.ej.estado()
        if estado["equity"] is None:
            return False
        return bool(estado["posicion"]) or not (estado["causas"] or estado["orden_pendiente"])

    def contexto(self, t, historial):
        ej = self.ej
        estado = ej.estado()
        equity = estado["equity"]
        riesgo = estado["riesgo"]
        base = riesgo["base_dia"] if riesgo["base_dia"] is not None else equity
        vence = ej.config.vence_declarado_utc
        minutos = (leer_fecha(vence) - t) // 60 if vence and self.modo != SANDBOX else PLAZO // 60
        tarifas = {}
        for s in sorted(historial):
            inst = ficha(s)
            tarifas[s] = dict(clase=inst.clase, fuente=inst.proveedor,
                              comision_pb_por_lado=str(inst.comision / PB),
                              friccion_pb_por_lado=str(ej.cfg.deslizamiento_pb),
                              swap_pb_por_hora=str(inst.swap / PB))
        posicion = None
        viva = ej.libro.intencion_viva()
        if estado["posicion"] and viva:
            posicion = dict(mercado=viva["mercado"], lado=estado["posicion"]["lado"],
                            entrada=str(viva["precio_medio"]), cantidad=str(estado["posicion"]["cantidad"]),
                            stop=str(viva["stop"]), objetivo=str(viva["objetivo"]))
        return dict(nivel=estado["nivel"] or 0, meta=str(estado["meta"]), piso=str(PISO),
                    minutos_restantes=int(max(0, minutos)), equity=moneda(equity), margen=moneda(equity - PISO),
                    racha_perdidas=riesgo["racha"], resultado_dia=moneda(equity - base),
                    riesgo_tope_usd=str(ej.limites.riesgo), costos_por_mercado=tarifas, posicion=posicion)

    def nivel_y_equity(self):
        estado = self.ej.estado()
        return estado["nivel"], None if estado["equity"] is None else moneda(estado["equity"])

    def registrar(self, decision, t, huella, mercados):
        if decision["accion"] not in ("LONG", "SHORT"):
            return None
        self.propuestas += 1
        return self.ej.proponer(decision, t, huella, list(mercados))["id"]

    def descartar(self, propuesta_id, motivo):
        if propuesta_id:
            p = self.ej.libro.propuesta(propuesta_id)
            if p and p["estado"] == "REGISTRADA":
                self.ej.libro.cerrar_propuesta(propuesta_id, "VENCIDA", motivo)

    def al_abrir(self, t_aplicacion, decision, propuesta_id):
        if decision["accion"] in ("LONG", "SHORT") and propuesta_id:
            return self.ej.ejecutar(propuesta_id)
        if decision["accion"] == "CERRAR":
            return self.ej.cerrar_por_modelo(decision.get("fundamento", ""), t_aplicacion - 60)
        return None

    def al_cerrar_vela(self, t, barras, decision):
        viva = self.ej.libro.intencion_viva()
        if viva and viva["mercado"] in barras:
            self.ej.al_marca(viva["mercado"], barras[viva["mercado"]].c)
        return []

    def sin_modelo(self, motivo):
        self.ej.sin_modelo(motivo)

    def rotulo(self):
        e = self.ej.estado()
        equity = "sin dato" if e["equity"] is None else f"USD {e['equity']:.2f}"
        return f"{self.modo} | {e['estado']} | Nivel {e['nivel']} | Equity de referencia {equity}"

    def resumen(self, final):
        e = self.ej.estado()
        cerradas = [i for i in self.ej.libro.intenciones() if i["estado"] == "CERRADA"]
        vetos = len(self.ej.libro.eventos("EJ_VETO"))
        equity = e["equity"]
        return dict(estado=final, modo=self.modo, nivel=e["nivel"], premio_simulado_usd="0.00",
                    equity_usd=None if equity is None else moneda(equity), posicion_abierta=bool(e["posicion"]),
                    operaciones_cerradas=len(cerradas), vetos=vetos, bloqueos=e["causas"],
                    incidentes=e["incidentes"],
                    pnl_neto_usd=moneda(sum((dec(i["pnl_neto"]) or D(0) for i in cerradas), D(0))),
                    nota="Resultados informados por la plataforma. No son fills simulados.")


__all__ = ["Adaptador", "AdaptadorLocal", "AdaptadorPlataforma", "DIA"]
