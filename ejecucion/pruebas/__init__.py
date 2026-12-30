"""Pruebas de aceptación de la ejecución. Sin red, sin claves reales y sin consultas a Codex.

Se corren con `python -B -m unittest` desde la carpeta del proyecto. El
diagnóstico rápido de INICIAR.cmd las omite (variable ASCENT_DIAGNOSTICO, la
misma convención que usan las pruebas largas del escáner): el simulador LOCAL
no depende de este paquete.
"""
import os
import unittest


def load_tests(loader, pruebas, patron):
    if os.environ.get("ASCENT_DIAGNOSTICO") == "1":
        return unittest.TestSuite()
    pruebas.addTests(loader.discover(start_dir=os.path.dirname(__file__), pattern=patron or "test_*.py"))
    return pruebas
