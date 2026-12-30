"""Exclusión entre procesos por entorno y cuenta.

Un solo proceso puede operar una cuenta de un entorno. El candado es un bloqueo
del sistema operativo sobre un archivo: se libera solo si el proceso termina,
aunque sea por un cierre brusco. No depende de borrar ningún archivo.
"""
import os
from pathlib import Path

from .errores import CandadoOcupado


class Candado:
    def __init__(self, ruta):
        self.ruta = Path(ruta)
        self._archivo = None

    def tomar(self):
        if self._archivo is not None:
            return self
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        archivo = open(self.ruta, "a+b")
        try:
            archivo.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(archivo.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(archivo.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            archivo.close()
            raise CandadoOcupado(
                "Otro proceso de AscentLab ya opera esta cuenta en este entorno. "
                "Cerrá esa ventana o usá la consola de operador para pausar.") from None
        self._archivo = archivo
        return self

    def soltar(self):
        archivo, self._archivo = self._archivo, None
        if archivo is None:
            return
        try:
            archivo.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(archivo.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(archivo.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            archivo.close()

    @property
    def tomado(self):
        return self._archivo is not None

    def __enter__(self):
        return self.tomar()

    def __exit__(self, *_):
        self.soltar()
