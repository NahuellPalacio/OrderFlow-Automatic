"""Monitor local de AscentLab. Solo lectura, solo en 127.0.0.1.

Uso habitual: abrir ABRIR-PANEL.cmd. Uso directo desde la carpeta del proyecto:

    .venv-panel\\Scripts\\python.exe -B panel\\monitor.py --abrir

No inicia Codex, no pide claves, no envía órdenes y no modifica los diarios.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser

ANFITRION = "127.0.0.1"
PUERTO = 8765
INTENTOS = 10


def puerto_libre(puerto):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((ANFITRION, puerto))
        except OSError:
            return False
    return True


def es_el_panel(puerto):
    """True si en ese puerto ya responde otra copia de este monitor."""
    try:
        with urllib.request.urlopen(f"http://{ANFITRION}:{puerto}/api/salud", timeout=1.5) as r:
            return json.loads(r.read(4096)).get("app") == "ascentlab-panel"
    except (OSError, ValueError, urllib.error.URLError):
        return False


def abrir_cuando_responda(url, puerto):
    for _ in range(80):
        if es_el_panel(puerto):
            webbrowser.open(url)
            return
        time.sleep(0.25)


def comprobar(resultados=None):
    """Autodiagnóstico sin red: dependencias, frontend, reglas del motor y diarios visibles."""
    from servidor.app import PANEL, PROYECTO
    from servidor.diarios import Almacen
    from servidor.reglas import leer_reglas

    carpeta = Path(resultados or PROYECTO / "resultados")
    compilado = (PANEL / "web" / "dist" / "index.html").is_file()
    reglas = leer_reglas(PROYECTO)
    sesiones = Almacen(carpeta).listar()
    demos = Almacen(PANEL / "demo", "demo").listar()
    print(f"Dependencias del panel      OK")
    print(f"Frontend compilado          {'OK' if compilado else 'FALTA panel/web/dist'}")
    print(f"Reglas leídas de motor.py   {'OK' if reglas else 'NO DISPONIBLES'}")
    print(f"Carpeta de diarios          {carpeta} ({'existe' if carpeta.is_dir() else 'todavía no existe'})")
    print(f"Sesiones visibles           {len(sesiones)}")
    print(f"Diarios de demostración     {len(demos)}")
    listo = compilado and reglas is not None
    print("PANEL LISTO" if listo else "PANEL INCOMPLETO")
    return 0 if listo else 1


def main(argv=None):
    p = argparse.ArgumentParser(description="Monitor local de AscentLab (solo lectura).")
    p.add_argument("--puerto", type=int, default=PUERTO, help=f"Puerto local. Por defecto {PUERTO}.")
    p.add_argument("--abrir", action="store_true", help="Abrir el navegador al iniciar.")
    p.add_argument("--resultados", type=Path,
                   help="Carpeta de diarios a observar. Por defecto, resultados del proyecto.")
    p.add_argument("--comprobar", action="store_true",
                   help="Revisar la instalación del panel y salir sin abrir nada.")
    a = p.parse_args(argv)
    if not 1024 <= a.puerto <= 65535:
        p.error("Elegí un puerto entre 1024 y 65535")
    if a.resultados is not None and not a.resultados.is_dir():
        p.error("La carpeta de resultados indicada no existe")

    try:
        import uvicorn
        from servidor.app import crear_app
    except ImportError:
        print("Faltan las dependencias del panel. Abrí ABRIR-PANEL.cmd para instalarlas.")
        return 1

    if a.comprobar:
        return comprobar(a.resultados)

    puerto = None
    for candidato in range(a.puerto, a.puerto + INTENTOS):
        if puerto_libre(candidato):
            puerto = candidato
            break
        if es_el_panel(candidato):
            url = f"http://{ANFITRION}:{candidato}/"
            print(f"El panel ya está abierto en {url}")
            if a.abrir:
                webbrowser.open(url)
            return 0
    if puerto is None:
        print(f"No hay un puerto libre entre {a.puerto} y {a.puerto + INTENTOS - 1}.")
        return 1

    app = crear_app(resultados=a.resultados)
    url = f"http://{ANFITRION}:{puerto}/"
    print()
    print("ASCENTLAB 0.4   |   PANEL LOCAL   |   SOLO LECTURA")
    print(f"Panel:    {url}")
    print(f"Diarios:  {a.resultados or 'carpeta resultados del proyecto'}")
    print("No inicia Codex, no pide claves, no envía órdenes y no modifica el piloto.")
    print("Pausar o cerrar: EJECUCION.cmd, en esta PC. El panel solo muestra el diario.")
    print("Para cerrar el monitor presioná Ctrl+C o cerrá esta ventana.")
    print()
    if a.abrir:
        threading.Thread(target=abrir_cuando_responda, args=(url, puerto), daemon=True).start()
    try:
        uvicorn.run(app, host=ANFITRION, port=puerto, log_level="warning", access_log=False)
    except KeyboardInterrupt:
        pass
    print("Monitor cerrado. El piloto y sus diarios no se vieron afectados.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
