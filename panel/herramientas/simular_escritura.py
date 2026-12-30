"""Escribe un diario ficticio de a poco, para ver el panel actualizarse sin recargar.

Sirve para verificar el monitor sin tocar los diarios reales ni consultar a Codex.
Hay que indicar una carpeta temporal y abrir el monitor apuntando a ella:

    python -B panel/herramientas/simular_escritura.py --carpeta %TEMP%\\ascent-prueba
    .venv-panel\\Scripts\\python.exe -B panel\\monitor.py --resultados %TEMP%\\ascent-prueba --puerto 8790 --abrir

Con --parcial algunas líneas se escriben en dos mitades, como una escritura interrumpida.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

PANEL = Path(__file__).resolve().parent.parent
RAIZ = PANEL.parent
ESCENARIOS = PANEL / "web" / "src" / "pruebas" / "escenarios"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--carpeta", type=Path, required=True, help="Carpeta temporal de resultados de prueba.")
    p.add_argument("--escenario", default="piloto-completo",
                   choices=sorted(f.stem for f in ESCENARIOS.glob("*.jsonl")))
    p.add_argument("--sesion", default="prueba-progresiva", help="Nombre de la sesión de prueba.")
    p.add_argument("--intervalo", type=float, default=1.0, help="Segundos entre líneas.")
    p.add_argument("--hasta", type=int, default=0, help="Cantidad de líneas a escribir. 0 escribe todas.")
    p.add_argument("--desde", type=int, default=0, help="Líneas ya escritas que se saltean.")
    p.add_argument("--parcial", action="store_true", help="Escribir una de cada cinco líneas en dos mitades.")
    a = p.parse_args(argv)

    destino = a.carpeta.resolve()
    reales = (RAIZ / "resultados").resolve()
    if destino == reales or reales in destino.parents:
        p.error("Esta herramienta no escribe en la carpeta resultados del proyecto. Usá una carpeta temporal.")
    if not 0 <= a.intervalo <= 60:
        p.error("El intervalo va de 0 a 60 segundos")

    lineas = (ESCENARIOS / f"{a.escenario}.jsonl").read_text(encoding="utf-8").splitlines()
    lineas = lineas[a.desde:a.hasta or None]
    carpeta = destino / a.sesion
    carpeta.mkdir(parents=True, exist_ok=True)
    archivo = carpeta / "diario.jsonl"
    print(f"Escribiendo {len(lineas)} líneas ficticias en {archivo}")
    for n, linea in enumerate(lineas, a.desde + 1):
        # Igual que piloto.Registro: se abre, se agrega una línea y se cierra.
        if a.parcial and n % 5 == 0:
            mitad = len(linea) // 2
            with archivo.open("a", encoding="utf-8") as f:
                f.write(linea[:mitad])
            time.sleep(max(a.intervalo, 0.2) * 2)
            with archivo.open("a", encoding="utf-8") as f:
                f.write(linea[mitad:] + "\n")
        else:
            with archivo.open("a", encoding="utf-8") as f:
                f.write(linea + "\n")
        print(f"  línea {n}", flush=True)
        time.sleep(a.intervalo)
    print("Listo.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
