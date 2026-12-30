"""Diario JSONL de la ejecución. Observabilidad, no fuente de verdad.

Los eventos nuevos llevan el prefijo `EJ_` y se escriben en el mismo
`diario.jsonl` de la sesión, junto a los de v0.3, que no cambian. Todo se
vincula por identificadores: propuesta_id, intencion_id, client_order_id y
order_id. Antes de escribir se quita cualquier clave que pudiera haberse colado.

  EJ_SESION, EJ_ESTADO            modo, cuenta enmascarada, armado o bloqueado y causas
  EJ_PROPUESTA, EJ_VETO           propuesta registrada y veto (local o de la plataforma)
  EJ_ENVIO, EJ_ACEPTACION         solicitud enviada y acuse; aceptación no es ejecución
  EJ_INCIERTA, EJ_RECUPERADA,     respuesta incierta, orden existente hallada y entrada
  EJ_SIN_EFECTO                   que la plataforma no registra
  EJ_FILL_PARCIAL, EJ_FILL_TOTAL  ejecuciones informadas por la plataforma
  EJ_PROTECCION, EJ_EMERGENCIA    cobertura SL/TP y política de emergencia
  EJ_CIERRE                       cierre confirmado o sin confirmar
  EJ_BLOQUEO, EJ_DESBLOQUEO,      bloqueos, mandos del operador, nivel, metas, flujo
  EJ_OPERADOR, EJ_NIVEL, EJ_META, EJ_META_NIVEL_4, EJ_FLUJO, EJ_CONCILIACION, EJ_RIESGO
"""
import json
import threading

from .secretos import redactar

VISIBLES = {"EJ_SESION", "EJ_VETO", "EJ_ENVIO", "EJ_ACEPTACION", "EJ_INCIERTA", "EJ_RECUPERADA", "EJ_SIN_EFECTO",
            "EJ_FILL_PARCIAL", "EJ_FILL_TOTAL", "EJ_PROTECCION", "EJ_EMERGENCIA", "EJ_CIERRE", "EJ_BLOQUEO",
            "EJ_DESBLOQUEO", "EJ_OPERADOR", "EJ_NIVEL", "EJ_META", "EJ_META_NIVEL_4", "EJ_MODELO", "EJ_FLUJO",
            "EJ_AJENO", "EJ_FIN_SESION"}
RESUMEN = ("causa", "motivo", "estado", "accion", "resultado", "operacion", "mercado", "lado", "cantidad",
           "precio", "pnl_neto", "aviso", "detalle", "nota")


def limpiar(evento):
    """Copia del evento sin secretos, lista para escribir."""
    return json.loads(redactar(json.dumps(evento, ensure_ascii=False, default=str)))


def legible(valor):
    """Texto corto de un estado para la consola: sin tipos internos ni secretos."""
    return redactar(json.dumps(valor, ensure_ascii=False, default=str)) if valor else "ninguna"


def una_linea(evento):
    partes = [f"{k}={evento[k]}" for k in RESUMEN if evento.get(k) not in (None, "", [])]
    return f"{evento.get('utc', '')} | {evento.get('tipo')} | " + " · ".join(partes)[:300]


class DiarioSeguro:
    """Envuelve el registro de la sesión. Redacta siempre y muestra lo importante en consola."""

    def __init__(self, destino, mostrar=print):
        self.destino, self.mostrar = destino, mostrar
        self._candado = threading.Lock()    # la sesión y la vigilancia escriben el mismo archivo

    def __call__(self, evento):
        limpio = limpiar(evento)
        with self._candado:
            self.destino(limpio)
        if self.mostrar and limpio.get("tipo") in VISIBLES:
            try:
                self.mostrar(una_linea(limpio))
            except Exception:
                pass
