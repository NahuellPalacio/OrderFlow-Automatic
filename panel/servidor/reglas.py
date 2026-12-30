"""Constantes del motor de simulación, leídas de `motor.py` sin modificarlo.

El panel no repite a mano los valores de Ascent. Si el motor no se puede leer,
la interfaz muestra «Sin dato» en las cifras que dependen de él.
"""
from __future__ import annotations

import importlib
from pathlib import Path
import sys


def leer_reglas(raiz_proyecto):
    raiz = str(Path(raiz_proyecto).resolve())
    if not (Path(raiz) / "motor.py").is_file():
        return None
    previo = sys.dont_write_bytecode
    agregado = raiz not in sys.path
    try:
        sys.dont_write_bytecode = True      # no dejar __pycache__ junto al piloto
        if agregado:
            sys.path.append(raiz)           # al final: nunca tapa módulos del monitor
        motor = importlib.import_module("motor")
        if Path(getattr(motor, "__file__", "")).resolve().parent != Path(raiz):
            return None
        return {
            "fuente": "motor.py",
            "inicio": str(motor.INICIO),
            "piso": str(motor.PISO),
            "objetivos": [str(x) for x in motor.OBJETIVOS],
            "premios": [str(x) for x in motor.PREMIOS],
            "ventana": int(motor.VENTANA),
            "plazo_dias": int(motor.PLAZO // motor.DIA),
            "riesgo_usd": str(motor.RIESGO),
            "reserva_usd": str(motor.RESERVA),
            "corte_dia_usd": str(motor.CORTE_DIA),
            "nocional_max_usd": str(motor.NOTIONAL_MAX),
        }
    except Exception:
        return None
    finally:
        sys.dont_write_bytecode = previo
        if agregado and raiz in sys.path:
            sys.path.remove(raiz)
